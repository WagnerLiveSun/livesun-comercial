"""Saldos e extrato com dados financeiros isolados em memória."""
import csv
import io
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from config.config import config
config['development'].SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
config['development'].SQLALCHEMY_ENGINE_OPTIONS = {'pool_pre_ping': True}
config['development'].ASAAS_ENABLED = False

from src.app import create_app
from src.models import db, Empresa, User, ContaBanco, FluxoContaModel, Entidade, Lancamento
from src.services.saldos_conta import extrato_conta, saldos_contas


def test_extrato_saldos_dashboard_e_csv():
    app = create_app('testing')
    app.config['WTF_CSRF_ENABLED'] = False
    with app.app_context():
        assert db.engine.dialect.name == 'sqlite' and db.engine.url.database in (None, ':memory:')
        db.drop_all()
        db.create_all()
        empresa = Empresa(nome='Empresa extrato', cnpj='12121212000112', plano='premium', atividade_relatorios=True)
        outra = Empresa(nome='Outra extrato', cnpj='34343434000134', plano='premium')
        db.session.add_all([empresa, outra]); db.session.flush()
        usuario = User(empresa_id=empresa.id, username='extrato', email='extrato@test.local', full_name='Teste', is_active=True, is_admin=True, role='admin')
        usuario.set_password('senha-teste')
        conta = ContaBanco(empresa_id=empresa.id, nome='Conta principal', banco='Banco', agencia='1', numero_conta='1', saldo_inicial=1000, ativo=True, tipo='Conta Corrente', is_principal=True)
        caixa = ContaBanco(empresa_id=empresa.id, nome='Caixa da empresa', banco='Caixa', agencia='1', numero_conta='4', saldo_inicial=75, ativo=True, tipo='Caixa')
        poupanca = ContaBanco(empresa_id=empresa.id, nome='Poupança empresa', banco='Banco', agencia='1', numero_conta='5', saldo_inicial=25, ativo=True, tipo='Conta Poupança')
        inativa = ContaBanco(empresa_id=empresa.id, nome='Conta inativa', banco='Banco', agencia='1', numero_conta='2', saldo_inicial=200, ativo=False)
        externa = ContaBanco(empresa_id=outra.id, nome='Conta externa', banco='Banco', agencia='1', numero_conta='3', saldo_inicial=5000, ativo=True)
        rece = FluxoContaModel(empresa_id=empresa.id, codigo='1.1', descricao='Recebimento', tipo='R', nivel_analitico=1, ativo=True)
        paga = FluxoContaModel(empresa_id=empresa.id, codigo='2.1', descricao='Pagamento', tipo='P', nivel_analitico=1, ativo=True)
        entidade = Entidade(empresa_id=empresa.id, nome='Cliente; teste', tipo='C', cnpj_cpf='12121212000113', ativo=True)
        db.session.add_all([usuario, conta, caixa, poupanca, inativa, externa, rece, paga, entidade]); db.session.flush()
        hoje = date.today(); inicio = hoje.replace(day=1); antes = inicio - timedelta(days=1)
        def adicionar(conta_obj, fluxo, dia, valor, status='pago', documento='DOC', vencimento=None):
            item = Lancamento(empresa_id=empresa.id, entidade_id=entidade.id, fluxo_conta_id=fluxo.id,
                              conta_banco_id=conta_obj.id, data_evento=dia, data_vencimento=vencimento or dia,
                              data_pagamento=dia if status == 'pago' else None, status=status,
                              valor_real=valor, valor_pago=valor if status == 'pago' else 0, numero_documento=documento)
            db.session.add(item)
        adicionar(conta, rece, antes, 200, documento='ANTERIOR')
        adicionar(conta, paga, inicio, 50, documento='PAGAMENTO')
        adicionar(conta, rece, inicio, 30, documento='RECEBIMENTO')
        adicionar(conta, paga, hoje, 25, status='aberto', documento='ABERTO')
        adicionar(conta, paga, hoje, 75, documento='PAGO-HOJE', vencimento=hoje)
        adicionar(conta, rece, hoje, 50, status='vencido', documento='VENCIDO')
        adicionar(conta, paga, hoje, 999, status='cancelado', documento='CANCELADO')
        adicionar(conta, rece, hoje + timedelta(days=1), 999, documento='FUTURO')
        adicionar(inativa, paga, hoje, 100, documento='INATIVA')
        db.session.commit()
        conta_id, externa_id, empresa_id, user_id, caixa_id = conta.id, externa.id, empresa.id, usuario.id, caixa.id
        anterior, linhas, final = extrato_conta(empresa_id, conta, inicio, hoje)
        assert anterior == Decimal('1200.00')
        assert [x['saldo'] for x in linhas] == [Decimal('1150.00'), Decimal('1180.00'), Decimal('1105.00')]
        assert final == Decimal('1105.00')
        assert saldos_contas(empresa_id, [conta, inativa], hoje)[inativa.id]['saldo'] == Decimal('100.00')
        client = app.test_client()
        with client.session_transaction() as sess:
            sess['_user_id'] = str(user_id); sess['_fresh'] = True
        query = f'conta_id={conta_id}&data_inicio={inicio.isoformat()}&data_fim={hoje.isoformat()}'
        page = client.get('/relatorios-p1/extrato-conta?' + query)
        assert page.status_code == 200
        body = page.get_data(as_text=True)
        assert 'extrato-tabela' in body and 'extrato-saldo' in body
        assert 'min-width: 15ch' in body and 'white-space: nowrap' in body
        assert 'extrato-entidade' in body and 'min-width: 15rem' in body and 'max-width: none' in body
        assert 'extrato-documento-texto' in body and 'max-width: 14ch' in body and 'title="PAGAMENTO"' in body
        assert '1.200,00' in body and '1.150,00' in body and '1.180,00' in body and '1.105,00' in body
        assert 'PAGAMENTO' in body and 'RECEBIMENTO' in body and 'FUTURO' not in body and 'ABERTO' not in body
        exported = client.get('/relatorios-p1/extrato-conta?' + query + '&formato=csv')
        rows = list(csv.reader(io.StringIO(exported.data.decode('utf-8-sig')), delimiter=';'))
        assert rows[1][-1] == '1200,00' and rows[-1][-1] == '1105,00'
        assert rows[2][4:] == ['-50,00', '1150,00'] and rows[3][2] == 'Cliente; teste'
        assert client.get(f'/relatorios-p1/extrato-conta?conta_id={externa_id}&data_inicio={inicio}&data_fim={hoje}').status_code == 404
        assert client.get(f'/relatorios-p1/extrato-conta?conta_id={conta_id}&data_inicio=2026-02-30&data_fim={hoje}&formato=csv').status_code == 400
        saldo_page = client.get('/relatorios-p1/saldo-contas').get_data(as_text=True)
        assert '1.105,00' in saldo_page and '1.305,00' in saldo_page
        assert 'Extrato por Conta' in saldo_page
        with patch('src.routes.dashboard.render_template', return_value='ok') as render:
            assert client.get('/financeiro').status_code == 200
            valores = render.call_args.kwargs
            assert valores['saldo_total'] == Decimal('1205.00')
            cards = {item['conta'].nome: item['saldo'] for item in valores['saldos_por_conta']}
            assert cards == {'Caixa da empresa': Decimal('75.00'), 'Conta principal': Decimal('1105.00'),
                             'Poupança empresa': Decimal('25.00')}
            assert valores['pagar_previsto_hoje'] == Decimal('25.00')
            assert valores['receber_previsto_hoje'] == Decimal('50.00')
            assert valores['disponibilidade_hoje'] == Decimal('1230.00')
        painel = client.get('/financeiro')
        assert painel.status_code == 200
        painel_texto = painel.get_data(as_text=True)
        assert 'title="Caixa da empresa"' in painel_texto and 'title="Conta principal"' in painel_texto
        assert 'title="Poupança empresa"' in painel_texto
        assert 'Conta Corrente · Conta principal' in painel_texto and 'Conta Poupança · Poupança empresa' in painel_texto
        assert 'Caixa · Caixa da empresa' in painel_texto
        assert painel_texto.count('saldo-conta-principal" title=') == 1
        assert 'saldo-principal-indicador">· Principal' in painel_texto
        assert 'Conta Corrente · Banco · 1' not in painel_texto
        assert 'Conta Corrente · Conta principal · 1' not in painel_texto
        assert '>Caixa da empresa</h6>' not in painel_texto and '>Conta principal</h6>' not in painel_texto
        assert 'Conta inativa' not in painel_texto and 'Conta externa' not in painel_texto
        assert '1.105,00' in painel_texto and '75,00' in painel_texto and '1.205,00' in painel_texto
        nova_conta = ContaBanco(empresa_id=empresa_id, nome='Nova conta de testes', banco='Banco',
                                agencia='1', numero_conta='987654', saldo_inicial=15,
                                ativo=True, tipo='Conta Corrente')
        db.session.add(nova_conta)
        db.session.commit()
        painel_nova_conta = client.get('/financeiro').get_data(as_text=True)
        assert 'Conta Corrente · Nova conta de testes' in painel_nova_conta
        assert '987654' not in painel_nova_conta
        db.session.get(ContaBanco, caixa_id).saldo_inicial = Decimal('-75.00')
        db.session.commit()
        painel_negativo = client.get('/financeiro').get_data(as_text=True)
        assert 'text-danger' in painel_negativo and '-75,00' in painel_negativo
        db.session.get(ContaBanco, conta_id).is_principal = False
        db.session.commit()
        painel_sem_principal = client.get('/financeiro').get_data(as_text=True)
        assert 'saldo-conta-principal" title=' not in painel_sem_principal
        assert 'saldo-principal-indicador">· Principal' not in painel_sem_principal
        from src.services.fluxo_relatorio import gerar_relatorio_fluxo
        with app.test_request_context('/'):
            from flask_login import login_user
            login_user(db.session.get(User, user_id))
            resultado = gerar_relatorio_fluxo(empresa_id, inicio, hoje, conta_banco_id=conta_id)
            assert resultado['totais']['total_previsto_p'] == 25.0
            assert resultado['totais']['total_realizado_p'] == 125.0
            assert resultado['totais']['saldo_disponivel'] == 1105.0
        sem_data = Lancamento(empresa_id=empresa_id, entidade_id=entidade.id, fluxo_conta_id=paga.id,
                              conta_banco_id=conta_id, data_evento=hoje, data_vencimento=hoje,
                              data_pagamento=None, status='pago', valor_real=5, valor_pago=5, numero_documento='SEM-DATA')
        db.session.add(sem_data); db.session.commit()
        aviso = client.get('/relatorios-p1/extrato-conta?' + query).get_data(as_text=True)
        assert 'pagos sem data de pagamento' in aviso and '1.105,00' in aviso
        csv_aviso = client.get('/relatorios-p1/extrato-conta?' + query + '&formato=csv').get_data(as_text=True)
        assert 'pagos sem data não incluídos' in csv_aviso
        assert 'Pagos sem data' in client.get('/relatorios-p1/saldo-contas').get_data(as_text=True)
        db.session.remove(); db.drop_all(); db.engine.dispose()