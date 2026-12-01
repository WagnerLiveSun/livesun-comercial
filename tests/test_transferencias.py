"""Transferências financeiras com banco isolado em memória."""
from datetime import date
from decimal import Decimal
from unittest.mock import patch

import pytest

from config.config import config
config['development'].SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
config['development'].SQLALCHEMY_ENGINE_OPTIONS = {'pool_pre_ping': True}
config['development'].ASAAS_ENABLED = False

from src.app import create_app
from src.models import db, Empresa, User, ContaBanco, Lancamento, ConciliacaoBancaria, ConciliacaoItem
from src.services.conciliacao import _encontrar_lancamento_correspondente


@pytest.fixture
def ambiente():
    app = create_app('testing')
    app.config['WTF_CSRF_ENABLED'] = False
    with app.app_context():
        assert db.engine.dialect.name == 'sqlite' and db.engine.url.database in (None, ':memory:')
        db.create_all()
        empresa = Empresa(nome='Empresa teste', cnpj='11111111000111', plano='premium', atividade_relatorios=True)
        outra = Empresa(nome='Outra empresa', cnpj='22222222000122', plano='premium')
        db.session.add_all([empresa, outra])
        db.session.flush()
        user = User(empresa_id=empresa.id, username='financeiro', email='transfer@test.local',
                    full_name='Financeiro', is_active=True, is_admin=True, role='admin')
        user.set_password('senha-apenas-teste-local')
        origem = ContaBanco(empresa_id=empresa.id, nome='Origem', banco='Banco', agencia='1', numero_conta='1', saldo_inicial=1000, ativo=True)
        destino = ContaBanco(empresa_id=empresa.id, nome='Destino', banco='Banco', agencia='1', numero_conta='2', saldo_inicial=100, ativo=True)
        externa = ContaBanco(empresa_id=outra.id, nome='Externa', banco='Banco', agencia='1', numero_conta='3', ativo=True)
        inativa = ContaBanco(empresa_id=empresa.id, nome='Inativa', banco='Banco', agencia='1', numero_conta='4', ativo=False)
        db.session.add_all([user, origem, destino, externa, inativa])
        db.session.commit()
        ids = dict(user=user.id, origem=origem.id, destino=destino.id, externa=externa.id, inativa=inativa.id)
        client = app.test_client()
        with client.session_transaction() as session:
            session['_user_id'] = str(ids['user'])
            session['_fresh'] = True
        yield app, client, ids
        db.session.remove()
        db.drop_all()
        db.engine.dispose()


def form(ids, **changes):
    values = dict(data='2026-11-20', valor='125.35', origem_id=str(ids['origem']),
                  destino_id=str(ids['destino']), motivo='Aporte de caixa')
    values.update(changes)
    return values


def test_transferencia_registra_duas_pontas_e_saldo(ambiente):
    app, client, ids = ambiente
    response = client.post('/lancamentos/transferencia', data=form(ids))
    assert response.status_code == 302
    itens = Lancamento.query.filter_by(fonte='transferencia').all()
    assert len(itens) == 2
    saida = next(item for item in itens if item.conta_banco_id == ids['origem'])
    entrada = next(item for item in itens if item.conta_banco_id == ids['destino'])
    assert saida.numero_documento == entrada.numero_documento == 'TRF-0001'
    assert saida.fluxo_conta.tipo == 'P' and entrada.fluxo_conta.tipo == 'R'
    assert saida.valor_pago == entrada.valor_pago == Decimal('125.35')
    assert saida.data_pagamento == entrada.data_pagamento == date(2026, 11, 20)
    assert saida.observacoes == entrada.observacoes == 'Aporte de caixa'
    page = client.get('/relatorios-p1/saldo-contas')
    assert page.status_code == 200
    assert '874,65' in page.get_data(as_text=True)
    assert '225,35' in page.get_data(as_text=True)
    listing = client.get('/lancamentos/').get_data(as_text=True)
    assert 'Transferência' in listing and 'Aporte de caixa' in listing
    for item in itens:
        for action in ('editar', 'deletar', 'pagar'):
            client.post(f'/lancamentos/{item.id}/{action}', data={})
        client.post(f'/fluxo/{item.fluxo_conta_id}/editar', data={'tipo': 'R' if item.fluxo_conta.tipo == 'P' else 'P'})
        client.post(f'/fluxo/{item.fluxo_conta_id}/deletar')
    assert Lancamento.query.filter_by(fonte='transferencia').count() == 2
    assert all(item.status == 'pago' and item.valor_pago == Decimal('125.35') for item in itens)
    assert saida.fluxo_conta.tipo == 'P' and saida.fluxo_conta.ativo
    assert entrada.fluxo_conta.tipo == 'R' and entrada.fluxo_conta.ativo
    encontrado, _ = _encontrar_lancamento_correspondente(saida.empresa_id, ids['origem'], {
        'data': saida.data_pagamento, 'valor': -saida.valor_pago, 'tipo_movimento': 'saida',
        'transaction_id': saida.referencia_banco,
    })
    assert encontrado is None


def test_numeracao_sequencial_preserva_documento_legado(ambiente):
    _, client, ids = ambiente
    assert client.post('/lancamentos/transferencia', data=form(ids)).status_code == 302
    registros = Lancamento.query.filter_by(fonte='transferencia').all()
    for item in registros:
        item.numero_documento = 'TRF-25d2dfa72edf4c5bba9a1e1aa7541636'
    db.session.commit()
    assert client.post('/lancamentos/transferencia', data=form(ids)).status_code == 302
    assert client.post('/lancamentos/transferencia', data=form(ids)).status_code == 302
    documentos = [item.numero_documento for item in Lancamento.query.filter_by(fonte='transferencia').all()]
    assert documentos.count('TRF-25d2dfa72edf4c5bba9a1e1aa7541636') == 2
    assert documentos.count('TRF-0001') == 2
    assert documentos.count('TRF-0002') == 2


def test_editar_transferencia_atualiza_ambas_pontas(ambiente):
    _, client, ids = ambiente
    client.post('/lancamentos/transferencia', data=form(ids))
    itens = Lancamento.query.filter_by(fonte='transferencia').all()
    item_id = itens[0].id
    page = client.get(f'/lancamentos/transferencia/{item_id}/editar?next=/lancamentos/?status=pago')
    assert page.status_code == 200
    body = page.get_data(as_text=True)
    assert 'Editar transferência TRF-0001' in body and '125.35' in body
    response = client.post(f'/lancamentos/transferencia/{item_id}/editar', data=form(
        ids, data='2026-11-25', valor='250.50', origem_id=str(ids['destino']),
        destino_id=str(ids['origem']), motivo='Correção', next='/lancamentos/?status=pago'))
    assert response.location == '/lancamentos/?status=pago'
    itens = Lancamento.query.filter_by(fonte='transferencia').all()
    saida = next(item for item in itens if item.fluxo_conta.tipo == 'P')
    entrada = next(item for item in itens if item.fluxo_conta.tipo == 'R')
    assert saida.conta_banco_id == ids['destino'] and entrada.conta_banco_id == ids['origem']
    assert all(i.valor_pago == Decimal('250.50') and i.data_pagamento == date(2026, 11, 25)
               and i.observacoes == 'Correção' and i.numero_documento == 'TRF-0001' for i in itens)
    page = client.get('/relatorios-p1/saldo-contas').get_data(as_text=True)
    assert '1.250,50' in page and '-150,50' in page


def test_excluir_transferencia_remove_ambas_pontas(ambiente):
    _, client, ids = ambiente
    client.post('/lancamentos/transferencia', data=form(ids))
    item_id = Lancamento.query.filter_by(fonte='transferencia').first().id
    listing = client.get('/lancamentos/').get_data(as_text=True)
    assert f'/lancamentos/transferencia/{item_id}/editar' in listing
    assert f'/lancamentos/transferencia/{item_id}/excluir' in listing
    response = client.post(f'/lancamentos/transferencia/{item_id}/excluir', data={'next': '/lancamentos/?status=pago'})
    assert response.location == '/lancamentos/?status=pago'
    assert Lancamento.query.filter_by(fonte='transferencia').count() == 0
    page = client.get('/relatorios-p1/saldo-contas').get_data(as_text=True)
    assert '1.000,00' in page and '100,00' in page


def test_editar_rejeita_conta_externa_e_preserva_dados(ambiente):
    _, client, ids = ambiente
    client.post('/lancamentos/transferencia', data=form(ids))
    item_id = Lancamento.query.filter_by(fonte='transferencia').first().id
    response = client.post(f'/lancamentos/transferencia/{item_id}/editar', data=form(
        ids, destino_id=str(ids['externa']), motivo='Não salvar'))
    assert response.status_code == 200
    assert 'Não salvar' in response.get_data(as_text=True)
    itens = Lancamento.query.filter_by(fonte='transferencia').all()
    assert all(i.observacoes == 'Aporte de caixa' for i in itens)
    assert {i.conta_banco_id for i in itens} == {ids['origem'], ids['destino']}


def test_inconsistencia_impede_edicao_e_exclusao(ambiente):
    _, client, ids = ambiente
    client.post('/lancamentos/transferencia', data=form(ids))
    itens = Lancamento.query.filter_by(fonte='transferencia').all()
    item_id = itens[0].id
    db.session.delete(itens[1])
    db.session.commit()
    assert client.post(f'/lancamentos/transferencia/{item_id}/editar', data=form(ids)).status_code == 302
    assert client.post(f'/lancamentos/transferencia/{item_id}/excluir').status_code == 302
    assert Lancamento.query.filter_by(fonte='transferencia').count() == 1


def test_conciliacao_existente_bloqueia_manutencao(ambiente):
    _, client, ids = ambiente
    client.post('/lancamentos/transferencia', data=form(ids))
    item = Lancamento.query.filter_by(fonte='transferencia').first()
    item_id, empresa_id = item.id, item.empresa_id
    conciliacao = ConciliacaoBancaria(empresa_id=empresa_id, conta_banco_id=item.conta_banco_id,
                                       periodo_inicio=date(2026, 11, 1), periodo_fim=date(2026, 11, 30))
    db.session.add(conciliacao)
    db.session.flush()
    db.session.add(ConciliacaoItem(empresa_id=empresa_id, conciliacao_id=conciliacao.id,
                                  lancamento_id=item_id, data_movimento=date(2026, 11, 20),
                                  valor_extrato=Decimal('125.35'), status='conciliado'))
    db.session.commit()
    client.post(f'/lancamentos/transferencia/{item_id}/editar', data=form(ids, valor='999'))
    client.post(f'/lancamentos/transferencia/{item_id}/excluir')
    itens = Lancamento.query.filter_by(fonte='transferencia').all()
    assert len(itens) == 2 and all(i.valor_pago == Decimal('125.35') for i in itens)


@pytest.mark.parametrize('acao', ['editar', 'excluir'])
def test_erro_de_commit_reverte_manutencao_completa(ambiente, acao):
    _, client, ids = ambiente
    client.post('/lancamentos/transferencia', data=form(ids))
    item_id = Lancamento.query.filter_by(fonte='transferencia').first().id
    with patch.object(db.session, 'commit', side_effect=RuntimeError('falha simulada')):
        client.post(f'/lancamentos/transferencia/{item_id}/{acao}', data=form(ids, valor='999'))
    itens = Lancamento.query.filter_by(fonte='transferencia').all()
    assert len(itens) == 2 and all(i.valor_pago == Decimal('125.35') for i in itens)


def test_manutencao_requer_empresa_e_csrf(ambiente):
    app, client, ids = ambiente
    client.post('/lancamentos/transferencia', data=form(ids))
    item_id = Lancamento.query.filter_by(fonte='transferencia').first().id
    empresa_externa = db.session.get(ContaBanco, ids['externa']).empresa_id
    usuario = db.session.get(User, ids['user'])
    usuario.empresa_id = empresa_externa
    db.session.commit()
    assert client.get(f'/lancamentos/transferencia/{item_id}/editar').status_code == 404
    assert client.post(f'/lancamentos/transferencia/{item_id}/excluir').status_code == 404
    usuario = db.session.get(User, ids['user'])
    usuario.empresa_id = db.session.get(ContaBanco, ids['origem']).empresa_id
    db.session.commit()
    app.config['WTF_CSRF_ENABLED'] = True
    assert client.post(f'/lancamentos/transferencia/{item_id}/editar', data=form(ids)).status_code == 400
    assert client.post(f'/lancamentos/transferencia/{item_id}/excluir').status_code == 400


def test_sequencia_por_empresa_e_acima_de_quatro_digitos(ambiente):
    _, client, ids = ambiente
    assert client.post('/lancamentos/transferencia', data=form(ids)).status_code == 302
    registros = Lancamento.query.filter_by(fonte='transferencia').all()
    for item in registros:
        item.numero_documento = 'TRF-9999'
    db.session.commit()
    assert client.post('/lancamentos/transferencia', data=form(ids)).status_code == 302
    assert Lancamento.query.filter_by(numero_documento='TRF-10000').count() == 2
    outra_conta = db.session.get(ContaBanco, ids['externa'])
    outra_empresa = outra_conta.empresa
    outro_user = User(empresa_id=outra_empresa.id, username='outro', email='outro-transfer@test.local',
                      full_name='Outro', is_active=True, is_admin=True, role='admin')
    outro_user.set_password('senha-apenas-teste-local')
    outra_destino = ContaBanco(empresa_id=outra_empresa.id, nome='Outro destino', banco='Banco',
                              agencia='1', numero_conta='5', ativo=True)
    db.session.add_all([outro_user, outra_destino])
    db.session.commit()
    outro_user_id, outra_destino_id, outra_empresa_id = outro_user.id, outra_destino.id, outra_empresa.id
    with client.session_transaction() as session:
        session['_user_id'] = str(outro_user_id)
        session['_fresh'] = True
    assert client.post('/lancamentos/transferencia', data=form(ids, origem_id=str(ids['externa']),
                                                               destino_id=str(outra_destino_id))).status_code == 302
    assert Lancamento.query.filter_by(empresa_id=outra_empresa_id, numero_documento='TRF-0001').count() == 2


@pytest.mark.parametrize('alteracao', [
    {'origem_id': 'externa'}, {'destino_id': 'externa'}, {'destino_id': 'inativa'},
    {'destino_id': 'origem'}, {'valor': '0'}, {'valor': '-1'}, {'valor': 'NaN'},
    {'valor': '1.001'}, {'data': '2026-02-30'}, {'motivo': '  '},
])
def test_rejeita_dados_invalidos_sem_movimentar(ambiente, alteracao):
    _, client, ids = ambiente
    alteracao = {key: str(ids[value]) if value in ids else value for key, value in alteracao.items()}
    response = client.post('/lancamentos/transferencia', data=form(ids, **alteracao))
    assert response.status_code == 200
    assert Lancamento.query.filter_by(fonte='transferencia').count() == 0


def test_erro_de_gravacao_reverte_as_duas_pontas(ambiente):
    _, client, ids = ambiente
    with patch.object(db.session, 'commit', side_effect=RuntimeError('falha simulada')):
        response = client.post('/lancamentos/transferencia', data=form(ids))
    assert response.status_code == 200
    assert Lancamento.query.filter_by(fonte='transferencia').count() == 0


def test_tela_filtra_empresa_e_csrf(ambiente):
    app, client, ids = ambiente
    page = client.get('/lancamentos/transferencia').get_data(as_text=True)
    assert 'Origem' in page and 'Destino' in page
    assert 'Externa' not in page and 'Inativa' not in page
    assert 'href="/lancamentos/transferencia"' in page
    assert 'Transferência entre contas' in page
    app.config['WTF_CSRF_ENABLED'] = True
    assert client.post('/lancamentos/transferencia', data=form(ids)).status_code == 400