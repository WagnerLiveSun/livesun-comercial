"""Cálculo de saldos realizados por conta e extrato analítico."""
from collections import defaultdict
from decimal import Decimal

from sqlalchemy import func
from sqlalchemy.orm import joinedload

from src.models import db, Lancamento, FluxoContaModel

ZERO = Decimal('0.00')


def movimentos_por_conta(empresa_id, data_fim, data_inicio=None, fim_exclusivo=False):
    query = (db.session.query(Lancamento.conta_banco_id, FluxoContaModel.tipo,
                              func.sum(Lancamento.valor_pago))
             .join(FluxoContaModel, Lancamento.fluxo_conta_id == FluxoContaModel.id)
             .filter(Lancamento.empresa_id == empresa_id, Lancamento.status == 'pago',
                     Lancamento.data_pagamento.isnot(None),
                     Lancamento.data_pagamento < data_fim if fim_exclusivo else Lancamento.data_pagamento <= data_fim,
                     FluxoContaModel.empresa_id == empresa_id, FluxoContaModel.tipo.in_(['P', 'R'])))
    if data_inicio:
        query = query.filter(Lancamento.data_pagamento >= data_inicio)
    result = defaultdict(lambda: {'entradas': ZERO, 'saidas': ZERO})
    for conta_id, tipo, valor in query.group_by(Lancamento.conta_banco_id, FluxoContaModel.tipo).all():
        result[conta_id]['entradas' if tipo == 'R' else 'saidas'] += Decimal(str(valor or 0))
    return result


def saldos_contas(empresa_id, contas, data_fim):
    movimentos = movimentos_por_conta(empresa_id, data_fim)
    return {conta.id: {
        'inicial': Decimal(str(conta.saldo_inicial or 0)),
        'entradas': movimentos[conta.id]['entradas'],
        'saidas': movimentos[conta.id]['saidas'],
        'saldo': Decimal(str(conta.saldo_inicial or 0)) + movimentos[conta.id]['entradas'] - movimentos[conta.id]['saidas'],
    } for conta in contas}


def extrato_conta(empresa_id, conta, inicio, fim):
    anteriores = movimentos_por_conta(empresa_id, inicio, fim_exclusivo=True)
    anterior = (Decimal(str(conta.saldo_inicial or 0)) + anteriores[conta.id]['entradas']
                - anteriores[conta.id]['saidas'])
    lancamentos = (Lancamento.query.options(joinedload(Lancamento.entidade), joinedload(Lancamento.fluxo_conta))
                   .join(FluxoContaModel, Lancamento.fluxo_conta_id == FluxoContaModel.id)
                   .filter(Lancamento.empresa_id == empresa_id, Lancamento.conta_banco_id == conta.id,
                           Lancamento.status == 'pago', Lancamento.data_pagamento.between(inicio, fim),
                           FluxoContaModel.empresa_id == empresa_id, FluxoContaModel.tipo.in_(['P', 'R']))
                   .order_by(Lancamento.data_pagamento, Lancamento.id).all())
    saldo = anterior
    linhas = []
    for lancamento in lancamentos:
        valor = Decimal(str(lancamento.valor_pago or 0))
        tipo = lancamento.fluxo_conta.tipo
        saldo += valor if tipo == 'R' else -valor
        linhas.append({'lancamento': lancamento, 'tipo': tipo, 'valor': valor, 'saldo': saldo})
    return anterior, linhas, saldo