import os
import logging
from decimal import Decimal, InvalidOperation
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from dotenv import load_dotenv
from flask import Flask, render_template, redirect, url_for
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from datetime import datetime
from werkzeug.middleware.proxy_fix import ProxyFix

# Load environment variables
load_dotenv()

# Import configuration
from config.config import config

# Import models
from src.models import db, User, Entidade, FluxoContaModel, ContaBanco, Lancamento, ConciliacaoBancaria, ConciliacaoItem
from src.access_control import current_user_has_permission
from src.services.planos import (
    get_plan_config,
    get_plan_label,
    is_basic_plan,
    is_intermediate_plan,
    is_premium_plan,
    plan_allows_endpoint,
    normalize_plan,
)

# Setup logging
import sys
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s %(levelname)s %(name)s %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler('app_errors.log', encoding='utf-8')
    ]
)
logger = logging.getLogger(__name__)


ENDPOINT_PERMISSION_MAP = {
    'dashboard.index': 'dashboard',
    'dashboard.comercial': 'dashboard',
    'dashboard.financeiro': 'dashboard',
    'dashboard.fiscal': 'dashboard',
    'dashboard.locacao': 'dashboard',
    'dashboard.propostas': 'dashboard',

    'entidades.index': 'entidades',
    'entidades.criar': 'entidades',
    'entidades.editar': 'entidades',
    'entidades.ver': 'entidades',
    'entidades.deletar': 'entidades',
    'entidades.api_search': 'entidades',

    'fluxo.index': 'fluxo',
    'fluxo.criar': 'fluxo',
    'fluxo.editar': 'fluxo',
    'fluxo.deletar': 'fluxo',
    'fluxo.api_search': 'fluxo',

    'contas_banco.index': 'contas_banco',
    'contas_banco.criar': 'contas_banco',
    'contas_banco.editar': 'contas_banco',
    'contas_banco.ver': 'contas_banco',
    'contas_banco.deletar': 'contas_banco',
    'contas_banco.api_search': 'contas_banco',

    'lancamentos.index': 'lancamentos',
    'lancamentos.criar': 'lancamentos',
    'lancamentos.transferencia': 'lancamentos',
    'lancamentos.transferencia_editar': 'lancamentos',
    'lancamentos.transferencia_excluir': 'lancamentos',
    'lancamentos.editar': 'lancamentos',
    'lancamentos.pagar': 'lancamentos',
    'lancamentos.deletar': 'lancamentos',
    'asaas_boleto.gerar': 'lancamentos',

    'comissoes.listar': 'comissoes',
    'comissoes.apurar': 'comissoes',
    'comissoes.relatorio': 'comissoes',
    'comissoes.parametros': 'comissoes',
    'comissoes.exportar_csv': 'comissoes',

    'nfse_nacional.index': 'nfse_nacional',
    'nfse_nacional.configuracoes': 'nfse_nacional',
    'nfse_nacional.tomadores': 'nfse_nacional',
    'nfse_nacional.servicos': 'nfse_nacional',
    'nfse_nacional.emissoes': 'nfse_nacional',
    'nfse_nacional.emissao_detalhe': 'nfse_nacional',
    'nfse_nacional.emissao_cancelar': 'nfse_nacional',

    'relatorios.listagem_lancamentos': 'relatorios',
    'relatorios.export_listagem_lancamentos': 'relatorios',
    'relatorios.listagem_notas_nfse': 'relatorios',
    'relatorios.export_listagem_notas_nfse': 'relatorios',
    'relatorios.fluxo_caixa': 'relatorios',
    'relatorios.fluxo_caixa_csv': 'relatorios',
    'relatorios.export_fluxo_caixa_csv': 'relatorios',
    'relatorios.export_fluxo_caixa': 'relatorios',
    'relatorios.fluxo_caixa_previsto': 'relatorios',
    'relatorios.fluxo_caixa_realizado': 'relatorios',
    'relatorio_fluxo.index': 'relatorios',
    'relatorio_fluxo.exportar': 'relatorios',

    'relatorios_p1.usuarios': 'relatorios',
    'relatorios_p1.entidades': 'relatorios',
    'relatorios_p1.clientes_comissao': 'relatorios',
    'relatorios_p1.orcamentos': 'relatorios',
    'relatorios_p1.compras': 'relatorios',
    'relatorios_p1.saldo_contas': 'relatorios',
    'relatorios_p1.extrato_conta': 'relatorios',
    'relatorios_p1.fluxo_categorias': 'relatorios',
    'relatorios_p1.nfse': 'relatorios',
    'relatorios_p1.locacao_pecas': 'relatorios',
    'relatorios_p1.locacao_contratos': 'relatorios',
    'relatorios_p1.locacao_manutencao': 'relatorios',
    'relatorios_p1.contratos': 'relatorios',

    'importacoes.importar_nfse': 'importar_nfse',
    'importacoes.importar_ofx': 'importar_ofx',

    'conciliacao.index': 'conciliacao',
    'conciliacao.nova': 'conciliacao',
    'conciliacao.detalhe': 'conciliacao',
    'conciliacao.reconciliar': 'conciliacao',
    'conciliacao.vincular_item': 'conciliacao',
    'conciliacao.desvincular_item': 'conciliacao',
    'auth.add_user': 'usuarios',
    'auth.controle_acesso': 'controle_acesso',
    'auth.controle_processos': 'controle_acesso',
    'auth.controle_usuario_permissoes': 'controle_acesso',

    'comercial_operacional.filiais_index': 'comercial_filiais',
    'comercial_operacional.filiais_criar': 'comercial_filiais',
    'comercial_operacional.filiais_editar': 'comercial_filiais',
    'comercial_operacional.filiais_deletar': 'comercial_filiais',
    'comercial_operacional.produtos_index': 'comercial_produtos',
    'comercial_operacional.produtos_criar': 'comercial_produtos',
    'comercial_operacional.produtos_editar': 'comercial_produtos',
    'comercial_operacional.produtos_deletar': 'comercial_produtos',
    'comercial_operacional.servicos_index': 'comercial_servicos',
    'comercial_operacional.servicos_criar': 'comercial_servicos',
    'comercial_operacional.servicos_editar': 'comercial_servicos',
    'comercial_operacional.servicos_deletar': 'comercial_servicos',
    'comercial_operacional.estoque_index': 'comercial_estoque',
    'comercial_operacional.estoque_criar': 'comercial_estoque',
    'comercial_operacional.compras_index': 'comercial_compras',
    'comercial_operacional.compras_criar': 'comercial_compras',
    'comercial_operacional.compras_detalhe': 'comercial_compras',
    'comercial_operacional.documentos_index': 'comercial_documentos',
    'comercial_operacional.documentos_criar': 'comercial_documentos',
    'comercial_operacional.documentos_detalhe': 'comercial_documentos',

    'comercial_operacional.tabelas_preco_index': 'comercial_tabelas_preco',
    'comercial_operacional.tabelas_preco_criar': 'comercial_tabelas_preco',
    'comercial_operacional.tabelas_preco_editar': 'comercial_tabelas_preco',
    'comercial_operacional.tabelas_preco_itens': 'comercial_tabelas_preco',
    'comercial_operacional.tabelas_preco_itens_adicionar': 'comercial_tabelas_preco',
    'comercial_operacional.tabelas_preco_itens_remover': 'comercial_tabelas_preco',

    'comercial_operacional.orcamentos_index': 'comercial_orcamentos',
    'comercial_operacional.orcamentos_criar': 'comercial_orcamentos',
    'comercial_operacional.orcamentos_detalhe': 'comercial_orcamentos',
    'comercial_operacional.orcamentos_converter': 'comercial_orcamentos',

    'comercial_operacional.pedidos_index': 'comercial_pedidos',
    'comercial_operacional.pedidos_detalhe': 'comercial_pedidos',
    'comercial_operacional.pedidos_faturar': 'comercial_pedidos',

    'comercial_operacional.pdv_index': 'comercial_pdv',
    'comercial_operacional.pdv_abrir': 'comercial_pdv',
    'comercial_operacional.pdv_vender': 'comercial_pdv',
    'comercial_operacional.pdv_venda_adicionar_item': 'comercial_pdv',
    'comercial_operacional.pdv_venda_finalizar': 'comercial_pdv',
    'comercial_operacional.pdv_fechar': 'comercial_pdv',

    'contratos.index': 'contratos_view',
    'contratos.visualizar': 'contratos_view',
    'contratos.editar': 'contratos_edit',
    'contratos.assinar': 'contratos_sign',
    'contratos.cancelar': 'contratos_delete',
    'contratos.historico': 'contratos_view',
    'contratos.clausulas_lista': 'clausulas_view',
    'contratos.clausulas_criar': 'clausulas_create',
    'contratos.clausulas_editar': 'clausulas_edit',
    'contratos.gerar_orcamento': 'contratos_create',
}


def _validate_production_settings(config_name: str):
    if config_name != 'production':
        return

    from src.core.database_config import missing_production_env

    missing = missing_production_env()
    if missing:
        raise RuntimeError(
            'Configuracao insegura para producao. Variaveis ausentes: '
            + ', '.join(missing)
        )

def create_app(config_name=None):
    """Application factory"""
    if config_name is None:
        config_name = os.getenv('FLASK_ENV', 'development')

    _validate_production_settings(config_name)
    
    app = Flask(__name__)
    app.config.from_object(config[config_name])
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=1)

    if config_name == 'production':
        app.config['PREFERRED_URL_SCHEME'] = 'https'
    
    # Ensure upload folder exists
    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
    
    # Initialize extensions
    from src.core.database_config import sqlalchemy_engine_options

    app.config.setdefault('SQLALCHEMY_ENGINE_OPTIONS', {})
    app.config['SQLALCHEMY_ENGINE_OPTIONS'].update(
        sqlalchemy_engine_options(app.config.get('SQLALCHEMY_DATABASE_URI', ''))
    )
    app.config.setdefault('RATELIMIT_ENABLED', config_name != 'testing')

    db.init_app(app)

    from src.core.tenant_context import register_tenant_session_events
    register_tenant_session_events()
    
    # Initialize Flask-WTF CSRF Protection
    from src.extensions import csrf
    csrf.init_app(app)
    from src.core.form_security import register_form_errors
    register_form_errors(app)
    
    @app.before_request
    def apply_tenant_rls_from_session():
        """Aplica RLS a partir da sessao autenticada, antes do user_loader."""
        from src.core.tenant_context import apply_postgres_tenant_context
        apply_postgres_tenant_context()

    # Initialize Flask-Login
    login_manager = LoginManager()
    login_manager.init_app(app)
    login_manager.login_view = 'auth.login'
    login_manager.login_message = None
    
    @login_manager.user_loader
    def load_user(user_id):
        return User.query.get(int(user_id))
    
    # Register blueprints
    from src.routes.auth import auth_bp
    from src.routes.dashboard import dashboard_bp
    from src.routes.entidades import entidades_bp
    from src.routes.fluxo import fluxo_bp
    from src.routes.contas_banco import contas_banco_bp
    from src.routes.lancamentos import lancamentos_bp
    from src.routes.relatorio_fluxo import relatorio_fluxo_bp
    from src.routes.relatorios import relatorios_bp
    from src.routes.comissoes import comissoes_bp
    from src.routes.importacoes import importacoes_bp
    from src.routes.nfse_nacional import nfse_nacional_bp
    from src.routes.conciliacao import conciliacao_bp
    from src.routes.comercial import comercial_webhook_bp
    from src.routes.asaas_boleto import asaas_boleto_bp
    from src.routes.inter_bolepix import inter_bolepix_bp
    from src.routes.cobrancas_bancarias import cobrancas_bancarias_bp
    from src.routes.admin_comercial import admin_comercial_bp
    from src.routes.comercial_operacional import comercial_bp
    from src.routes.locacao import locacao_bp
    from src.routes.contratos import contratos_bp
    from src.routes.relatorios_p1 import relatorios_p1_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(entidades_bp)
    app.register_blueprint(fluxo_bp)
    app.register_blueprint(contas_banco_bp)
    app.register_blueprint(lancamentos_bp)
    app.register_blueprint(relatorio_fluxo_bp)
    app.register_blueprint(relatorios_bp)
    app.register_blueprint(comissoes_bp)
    app.register_blueprint(importacoes_bp)
    app.register_blueprint(nfse_nacional_bp)
    app.register_blueprint(conciliacao_bp)
    app.register_blueprint(comercial_webhook_bp)
    app.register_blueprint(asaas_boleto_bp)
    app.register_blueprint(inter_bolepix_bp)
    app.register_blueprint(cobrancas_bancarias_bp)
    app.register_blueprint(admin_comercial_bp)
    app.register_blueprint(comercial_bp)
    app.register_blueprint(locacao_bp)
    app.register_blueprint(contratos_bp)
    app.register_blueprint(relatorios_p1_bp)
    from src.routes.central_integracao import register as register_central
    from src.routes.central_backoffice import central_admin
    register_central(app, config_name)
    app.register_blueprint(central_admin)

    @app.route('/suporte')
    def suporte():
        return render_template('suporte.html')

    @app.route('/uploads/<path:filename>')
    def uploaded_file(filename):
        """Serve arquivos do diretório de uploads."""
        from flask import send_from_directory
        upload_folder = app.config.get('UPLOAD_FOLDER', os.path.join(os.path.dirname(__file__), '..', '..', 'uploads'))
        return send_from_directory(upload_folder, filename)

    @app.template_filter('brl')
    def format_brl(value):
        """Format numeric values using pt-BR currency style."""
        if value is None:
            value = 0
        try:
            num = Decimal(str(value)).quantize(Decimal('0.01'))
        except (InvalidOperation, ValueError, TypeError):
            num = Decimal('0.00')
        formatted = f"{num:,.2f}"
        return formatted.replace(',', 'X').replace('.', ',').replace('X', '.')

    @app.template_filter('documento')
    def format_documento(value):
        digits = ''.join(ch for ch in str(value or '') if ch.isdigit())
        if len(digits) == 11:
            return f'{digits[:3]}.{digits[3:6]}.{digits[6:9]}-{digits[9:]}'
        if len(digits) == 14:
            return f'{digits[:2]}.{digits[2:5]}.{digits[5:8]}/{digits[8:12]}-{digits[12:]}'
        return str(value or '-')

    @app.template_filter('numero_nfse')
    def format_numero_nfse(value):
        digits = ''.join(ch for ch in str(value or '') if ch.isdigit())
        return digits.zfill(9) if digits else '-'

    @app.template_filter('nl2br')
    def nl2br(value):
        """Convert newlines to <br> tags."""
        if value is None:
            return ''
        return str(value).replace('\n', '<br>\n')
    
    # Register context processors
    @app.context_processor
    def inject_user():
        from flask import url_for
        from werkzeug.routing import BuildError

        def safe_url_for(endpoint, **values):
            try:
                return url_for(endpoint, **values)
            except BuildError:
                return None

        from src.utils import get_empresa_logo
        from src.access_control import can_access_dashboard
        from src.services.authorization import can_access_endpoint, endpoint_plan_allows
        from src.services.assinatura import ServicoAssinatura
        from src.models import AssinaturaEmpresa

        assinatura_pagamento_pendente = False
        from src.services.central_assinaturas import enabled as central_enabled
        if current_user.is_authenticated and getattr(current_user, 'empresa_id', None) and not central_enabled():
            assinatura_menu = AssinaturaEmpresa.query.filter_by(empresa_id=current_user.empresa_id).first()
            assinatura_pagamento_pendente = ServicoAssinatura.exige_pagamento_apos_trial(assinatura_menu)

        return {
            'current_user': current_user,
            'year': datetime.now().year,
            'current_year': datetime.now().year,
            'powered_by': 'LiveSun Comercial',
            'safe_url_for': safe_url_for,
            'has_permission': current_user_has_permission,
            'can_access_dashboard': lambda endpoint: not assinatura_pagamento_pendente and can_access_dashboard(current_user, endpoint),
            'can_access_endpoint': lambda endpoint: not assinatura_pagamento_pendente and can_access_endpoint(current_user, endpoint),
            'assinatura_pagamento_pendente': assinatura_pagamento_pendente,
            'get_empresa_logo': get_empresa_logo,
            'current_plan': normalize_plan(getattr(getattr(current_user, 'empresa', None), 'plano', 'premium')),
            'current_plan_label': get_plan_label(getattr(getattr(current_user, 'empresa', None), 'plano', 'premium')),
            'current_plan_config': get_plan_config(getattr(getattr(current_user, 'empresa', None), 'plano', 'premium')),
            'is_basic_plan': is_basic_plan(getattr(getattr(current_user, 'empresa', None), 'plano', 'premium')),
            'is_intermediate_plan': is_intermediate_plan(getattr(getattr(current_user, 'empresa', None), 'plano', 'premium')),
            'is_premium_plan': is_premium_plan(getattr(getattr(current_user, 'empresa', None), 'plano', 'premium')),
            'plan_allows_endpoint': lambda endpoint_name: endpoint_plan_allows(getattr(getattr(current_user, 'empresa', None), 'plano', 'premium'), endpoint_name),
            'has_activity': lambda activity: getattr(getattr(current_user, 'empresa', None), f'atividade_{activity}', False),
        }


    def _user_has_activity(user, activity: str) -> bool:
        """Verifica se a empresa do usuário tem a atividade habilitada (usado no before_request)."""
        empresa = getattr(user, 'empresa', None)
        if empresa is None:
            return False
        return bool(getattr(empresa, f'atividade_{activity}', False))

    @app.before_request
    def enforce_process_permissions():
        from src.core.tenant_context import apply_postgres_tenant_context, persist_auth_tenant_session

        if current_user.is_authenticated:
            persist_auth_tenant_session(current_user)
            apply_postgres_tenant_context()

        if not current_user.is_authenticated:
            return None

        from flask import request, flash
        from flask_login import logout_user
        endpoint_name = request.endpoint
        if not endpoint_name:
            return None
        from src.services.central_assinaturas import enabled as central_enabled, check as central_check
        managed_by_central = central_enabled()
        from src.services.central_autocadastro import awaits_approval
        if (getattr(current_user,'empresa_id',None) is not None and awaits_approval(current_user.empresa_id)
                and endpoint_name not in ('auth.logout','static','suporte') and not endpoint_name.startswith('central_integracao.')):
            from src.core.commercial_access import CommercialAccessError
            raise CommercialAccessError('Seu cadastro foi recebido e aguarda habilitação pela LiveSun. Fale com nossa equipe para acompanhar o atendimento.')
        if managed_by_central and getattr(current_user, 'empresa_id', None) is not None:
            if endpoint_name not in ('auth.logout', 'static', 'suporte', 'central_integracao.webhook',
                    'central_integracao.state', 'central_integracao.purge') and not endpoint_name.startswith(('central_admin.', 'admin_comercial.')):
                central_check(current_user.empresa_id)

        # Trial vencido: autenticar permite regularizar, não executar rotinas.
        # Não isentar todo auth.* (há gravações administrativas nesse blueprint).
        if not managed_by_central and getattr(current_user, 'empresa_id', None) is not None:
            from src.models import AssinaturaEmpresa
            from src.services.assinatura import ServicoAssinatura
            assinatura_trial = AssinaturaEmpresa.query.filter_by(
                empresa_id=current_user.empresa_id,
            ).first()
            if ServicoAssinatura.exige_pagamento_apos_trial(assinatura_trial):
                permitidos = {'auth.assinatura', 'auth.logout', 'suporte'}
                if endpoint_name not in permitidos and not endpoint_name.startswith('static'):
                    flash('Seu período de teste terminou. Conclua a assinatura e aguarde a confirmação do pagamento.', 'warning')
                    return redirect(url_for('auth.assinatura'))

        # ------------------------------------------------------------------
        # Controle de acesso por assinatura (Backoffice Comercial tem autoridade).
        # Bloqueia usuários da empresa quando a assinatura está suspensa,
        # cancelada ou excluída. Admins LiveSun (sem empresa) e rotas de
        # autenticação/backoffice ficam isentos.
        # ------------------------------------------------------------------
        if not managed_by_central and not endpoint_name.startswith(('auth.', 'admin_comercial.', 'static')):
            from src.models import AssinaturaEmpresa
            assinatura = None
            try:
                assinatura = AssinaturaEmpresa.query.filter_by(
                    empresa_id=getattr(current_user, 'empresa_id', None)
                ).first()
            except Exception:
                assinatura = None

            if assinatura and assinatura.status in {'suspensa', 'cancelada', 'excluida'}:
                bloqueio_label = {
                    'suspensa': 'suspensa',
                    'cancelada': 'cancelada',
                    'excluida': 'excluída',
                }.get(assinatura.status, assinatura.status)
                logout_user()
                flash(
                    f'A assinatura da sua empresa está {bloqueio_label}. '
                    f'Entre em contato com o suporte para regularizar o acesso.',
                    'danger',
                )
                return redirect(url_for('auth.login'))

        company_plan = normalize_plan(getattr(getattr(current_user, 'empresa', None), 'plano', 'premium'))
        from src.services.authorization import can_access_endpoint, endpoint_is_managed
        if endpoint_is_managed(endpoint_name):
            if not can_access_endpoint(current_user, endpoint_name):
                from flask import abort
                # Dashboard negado nunca redireciona para si mesmo.
                if endpoint_name.startswith('dashboard.'):
                    abort(403)
                flash('Recurso indisponível para o plano, módulo ou permissões do usuário.', 'warning')
                return redirect(url_for('dashboard.index'))
            user_role = (getattr(current_user, 'role', 'viewer') or 'viewer').strip().lower()
            if (
                not getattr(current_user, 'is_admin', False)
                and user_role == 'viewer'
                and request.method in {'POST', 'PUT', 'PATCH', 'DELETE'}
            ):
                flash('Seu perfil Viewer possui acesso apenas para consulta (somente leitura).', 'warning')
                return redirect(url_for('dashboard.index'))
            return None

        if not plan_allows_endpoint(company_plan, endpoint_name):
            flash('Este recurso não está disponível no seu plano atual.', 'warning')
            if endpoint_name.startswith('dashboard.'):
                abort(403)
            return redirect(url_for('dashboard.index'))

        permission_key = ENDPOINT_PERMISSION_MAP.get(endpoint_name)
        if not permission_key:
            return None

        if not current_user_has_permission(permission_key):
            flash('Acesso negado para este processo no seu papel atual.', 'danger')
            if endpoint_name.startswith('dashboard.'):
                abort(403)
            return redirect(url_for('dashboard.index'))

        # Gate por atividade do módulo (definida pelo Backoffice Comercial).
        # Relatórios só são expostos quando a empresa possui a atividade
        # `relatorios` habilitada — evita acesso direto a rotas de relatório
        # mesmo quando o plano autoriza o endpoint (ex.: basic com acesso a
        # listagens básicas). Admins LiveSun (sem empresa) ficam isentos pois
        # o backoffice administra a própria empresa.
        if (
            not getattr(current_user, 'is_admin', False)
            and not getattr(current_user, 'empresa_id', None) is None
            and endpoint_name.startswith(('relatorios.', 'relatorios_p1.', 'relatorio_fluxo.'))
            and not _user_has_activity(current_user, 'relatorios')
        ):
            flash('Os relatórios não estão habilitados para a sua empresa no momento.', 'warning')
            return redirect(url_for('dashboard.index'))

        # Viewer é estritamente leitura: bloqueia qualquer tentativa de escrita.
        # Mantemos essa regra central para evitar lacunas em rotas individuais.
        user_role = (getattr(current_user, 'role', 'viewer') or 'viewer').strip().lower()
        if (
            not getattr(current_user, 'is_admin', False)
            and user_role == 'viewer'
            and request.method in {'POST', 'PUT', 'PATCH', 'DELETE'}
        ):
            flash('Seu perfil Viewer possui acesso apenas para consulta (somente leitura).', 'warning')
            return redirect(url_for('dashboard.index'))

        return None
    
    # Create database tables and required directories
    with app.app_context():
        # Create required directories for NFS-e Nacional
        xsd_dir = os.getenv('NFS_XSD_DIR', os.path.join(os.path.dirname(__file__), '..', '..', 'NFS_XSD_DIR'))
        xml_out_dir = os.getenv('NFS_XML_OUT_DIR', os.path.join(os.path.dirname(__file__), '..', '..', 'dist', 'data', 'XML'))
        upload_folder = os.getenv('UPLOAD_FOLDER', os.path.join(os.path.dirname(__file__), '..', '..', 'uploads'))
        
        for directory in [xsd_dir, xml_out_dir, upload_folder]:
            os.makedirs(directory, exist_ok=True)
            logger.info(f'Directory ensured: {directory}')
        
        from src.core.database_config import is_postgresql_configured
        if is_postgresql_configured():
            logger.info('PostgreSQL runtime: pulando db.create_all() e _ensure_schema_compatibility() (DDL via owner/migrations; livesun_api sem CREATE).')
        else:
            db.create_all()
            _ensure_schema_compatibility()
            logger.info('Database tables created successfully')
        _bootstrap_admin_user()
        try:
            _bootstrap_livesun_admin(platform_context=True)
        except Exception as exc:
            from sqlalchemy.exc import SQLAlchemyError

            db.session.rollback()
            if is_postgresql_configured() and isinstance(exc, SQLAlchemyError):
                logger.warning(
                    'Bootstrap livesun admin ignorado no PostgreSQL (RLS/policy do owner?): %s',
                    exc,
                )
            else:
                raise
        # Cache cleared - function renamed from _bootstrap_backoffice_admin to _bootstrap_livesun_admin
    
    # Error handlers
    @app.errorhandler(404)
    def not_found(error):
        return render_template('errors/404.html'), 404
    
    @app.errorhandler(403)
    def forbidden(error):
        return render_template('errors/403.html'), 403
    
    @app.errorhandler(500)
    def internal_error(error):
        import traceback
        logger.error('Erro interno no servidor: %s\n%s', error, traceback.format_exc())
        db.session.rollback()
        mensagem = "Ocorreu um erro inesperado. Nossa equipe já foi notificada. Tente novamente ou entre em contato com o suporte."
        return render_template('errors/500.html', mensagem=mensagem), 500

    @app.teardown_request
    def _teardown_db_session(exc):
        if exc is not None:
            db.session.rollback()
        # O Flask-Login cacheia o usuario em ``g._login_user`` e o ``g`` pertence
        # ao app context (nao ao request). Quando o app context e reutilizado
        # entre requisicoes (ex.: testes com ``app_context().push()`` ou
        # servidores com app context persistente), o usuario cacheado fica
        # apontando para objetos ORM ja desanexados por ``session.remove()``,
        # quebrando qualquer acesso lazy (ex.: ``current_user.empresa``) com
        # DetachedInstanceError. Descartar o cache forca o user_loader a
        # recarregar o usuario na proxima requisicao, ja dentro da nova sessao.
        try:
            from flask import g

            g.pop('_login_user', None)
        except Exception:  # pragma: no cover - defensivo
            logger.debug('Nao foi possivel limpar o cache de usuario do Flask-Login', exc_info=True)
        db.session.remove()
    
    # Shell context for flask shell
    @app.shell_context_processor
    def make_shell_context():
        return {
            'db': db,
            'User': User,
            'Entidade': Entidade,
            'FluxoContaModel': FluxoContaModel,
            'ContaBanco': ContaBanco,
            'Lancamento': Lancamento,
            'ConciliacaoBancaria': ConciliacaoBancaria,
            'ConciliacaoItem': ConciliacaoItem
        }
    
    logger.info(f'Application created with {config_name} configuration')
    
    return app


def _bootstrap_admin_user():
    """Bootstrap admin user only when explicitly enabled via env vars."""
    if os.getenv('ENABLE_BOOTSTRAP_ADMIN', 'false').lower() != 'true':
        return

    from src.models import Empresa

    company_name = os.getenv('BOOTSTRAP_COMPANY_NAME', 'Empresa Inicial')
    company_cnpj = os.getenv('BOOTSTRAP_COMPANY_CNPJ', '')
    admin_username = os.getenv('BOOTSTRAP_ADMIN_USERNAME', 'owner')
    admin_email = os.getenv('BOOTSTRAP_ADMIN_EMAIL', '')
    admin_password = os.getenv('BOOTSTRAP_ADMIN_PASSWORD', '')

    if not company_cnpj or not admin_email or not admin_password:
        logger.warning(
            'Bootstrap admin habilitado, mas variaveis obrigatorias ausentes. '
            'Defina BOOTSTRAP_COMPANY_CNPJ, BOOTSTRAP_ADMIN_EMAIL e BOOTSTRAP_ADMIN_PASSWORD.'
        )
        return

    if len(admin_password) < 10:
        logger.warning('Bootstrap admin ignorado: senha deve ter ao menos 10 caracteres.')
        return

    empresa = Empresa.query.filter_by(cnpj=company_cnpj).first()
    if not empresa:
        empresa = Empresa(nome=company_name, cnpj=company_cnpj)
        db.session.add(empresa)
        db.session.commit()

    admin_user = User.query.filter_by(empresa_id=empresa.id, username=admin_username).first()
    if admin_user:
        return

    existing_global_admin = User.query.filter_by(username=admin_username).first()
    if existing_global_admin:
        return

    admin_user = User(
        username=admin_username,
        email=admin_email,
        full_name='Administrador',
        is_admin=True,
        is_active=True,
        empresa_id=empresa.id
    )
    admin_user.set_password(admin_password)
    db.session.add(admin_user)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()


def _bootstrap_livesun_admin(platform_context=False):
    """Cria usuário admin da LiveSun (sem empresa) para acesso ao backoffice.
    
    Configurável via variáveis de ambiente (.env):
    - LIVESUN_ADMIN_USERNAME
    - LIVESUN_ADMIN_PASSWORD
    - LIVESUN_ADMIN_EMAIL
    """
    import os
    
    # Todas as credenciais devem vir do .env - sem valores padrão hardcoded
    livesun_username = (os.getenv('LIVESUN_ADMIN_USERNAME') or '').strip()
    livesun_password = (os.getenv('LIVESUN_ADMIN_PASSWORD') or '').strip()
    livesun_email = (os.getenv('LIVESUN_ADMIN_EMAIL') or '').strip()
    
    logger.info(f'Lendo .env: USERNAME={livesun_username}, EMAIL={livesun_email}, PASSWORD={"***" if livesun_password else "vazio"}')
    
    # Só cria se todas as variáveis estiverem configuradas
    if not livesun_username or not livesun_password or not livesun_email:
        logger.warning('Bootstrap livesun admin: variáveis não configuradas no .env')
        logger.warning(f'  - USERNAME: {"OK" if livesun_username else "FALTANDO"}')
        logger.warning(f'  - PASSWORD: {"OK" if livesun_password else "FALTANDO"}')
        logger.warning(f'  - EMAIL: {"OK" if livesun_email else "FALTANDO"}')
        return
    
    if len(livesun_password) < 8:
        logger.warning('Bootstrap livesun admin ignorado: senha deve ter ao menos 8 caracteres')
        return

    # Verifica se usuário já existe sem empresa
    # Sem contexto de plataforma aqui: a policy de login/bootstrap permite
    # SELECT/INSERT sem app.empresa_id (pre-autenticacao). Definir '0' aqui
    # quebraria o WITH CHECK atual (users: NULL = '0' e falso).
    livesun_user = User.query.filter_by(username=livesun_username, empresa_id=None).first()
    if livesun_user:
        logger.info(f'Bootstrap livesun admin: usuário {livesun_username} já existe (sem empresa)')
        return

    # Verifica se username existe com empresa
    user_with_empresa = User.query.filter_by(username=livesun_username).first()
    if user_with_empresa:
        logger.warning(f'Bootstrap livesun admin ignorado: username {livesun_username} já existe')
        return

    # Verifica se email já existe
    existing_email = User.query.filter_by(email=livesun_email).first()
    if existing_email:
        logger.warning(f'Bootstrap livesun admin ignorado: email {livesun_email} já cadastrado')
        return

    admin = User(
        username=livesun_username,
        email=livesun_email,
        full_name='LiveSun Administrador',
        is_admin=True,
        is_active=True,
        role='admin',
        empresa_id=None  # Sem empresa - acesso ao backoffice de todas
    )
    admin.set_password(livesun_password)
    db.session.add(admin)
    try:
        db.session.commit()
        logger.info(f'Usuário livesun admin criado com sucesso: {livesun_username}')
    except IntegrityError as e:
        logger.error(f'Bootstrap livesun admin erro: {e}')
        db.session.rollback()


def _ensure_schema_compatibility():
    """Ensure required columns exist in databases created before recent releases."""
    try:
        # Altera empresa_id para permitir NULL (para admins LiveSun sem empresa)
        _ensure_column_nullable('users', 'empresa_id', 'INTEGER')
        
        _ensure_columns(
            'users',
            {
                'dashboard_chart_days': 'dashboard_chart_days INTEGER DEFAULT 30',
                'role': "role VARCHAR(20) DEFAULT 'viewer'"
            }
        )

        _ensure_columns(
            'empresas',
            {
                'plano': "plano VARCHAR(20) DEFAULT 'premium'",
                'nome_fantasia': "nome_fantasia VARCHAR(150)",
                'atividade_propostas': 'atividade_propostas BOOLEAN DEFAULT FALSE',
                'atividade_dashboard': 'atividade_dashboard BOOLEAN DEFAULT TRUE',
                'atividade_relatorios': 'atividade_relatorios BOOLEAN DEFAULT FALSE',
                'usuarios_maximos': 'usuarios_maximos INTEGER DEFAULT 5',
            }
        )

        _ensure_columns(
            'entidades',
            {
                'aliquota_comissao_especifica': 'aliquota_comissao_especifica DECIMAL(5,2) NULL',
                'valor_repasse': 'valor_repasse DECIMAL(10,2) DEFAULT 0.00',
                'vendedor_id': 'vendedor_id INTEGER NULL'
            }
        )

        _ensure_columns(
            'lancamentos',
            {
                'valor_imposto': 'valor_imposto DECIMAL(15,2) DEFAULT 0.00',
                'valor_outros_custos': 'valor_outros_custos DECIMAL(15,2) DEFAULT 0.00'
            }
        )

        _ensure_column_type(
            'importacao_nfse',
            'descricao_servico',
            'TEXT'
        )

        _ensure_columns(
            'assinatura_empresa',
            {
                'data_exclusao': 'data_exclusao DATETIME NULL',
            }
        )
    except Exception as exc:
        import traceback
        logger.error('Erro ao verificar/atualizar compatibilidade de schema: %s\n%s', exc, traceback.format_exc())


def _ensure_columns(table_name, expected_columns):
    """Add missing columns to an existing table without dropping data."""
    inspector = inspect(db.engine)
    existing_tables = set(inspector.get_table_names())
    if table_name not in existing_tables:
        return

    existing_columns = {col['name'] for col in inspector.get_columns(table_name)}
    with db.engine.begin() as conn:
        for column_name, column_def in expected_columns.items():
            if column_name in existing_columns:
                continue
            conn.execute(text(f'ALTER TABLE {table_name} ADD COLUMN {column_def}'))
            logger.info('Coluna adicionada: %s.%s', table_name, column_name)


def _ensure_column_type(table_name, column_name, column_type):
    """Adjust an existing column type when the backend supports it."""
    if db.engine.dialect.name != 'mysql':
        return

    inspector = inspect(db.engine)
    existing_tables = set(inspector.get_table_names())
    if table_name not in existing_tables:
        return

    existing_columns = {col['name'] for col in inspector.get_columns(table_name)}
    if column_name not in existing_columns:
        return

    with db.engine.begin() as conn:
        conn.execute(text(f'ALTER TABLE {table_name} MODIFY COLUMN {column_name} {column_type}'))
        logger.info('Coluna convertida para %s.%s -> %s', table_name, column_name, column_type)


def _ensure_column_nullable(table_name, column_name, column_type):
    """Altera uma coluna para permitir NULL."""
    inspector = inspect(db.engine)
    existing_tables = set(inspector.get_table_names())
    if table_name not in existing_tables:
        return

    columns_info = inspector.get_columns(table_name)
    column_info = next((col for col in columns_info if col['name'] == column_name), None)
    if not column_info:
        return

    # Se já é nullable, não faz nada
    if column_info.get('nullable', True):
        return

    try:
        dialect = db.engine.dialect.name
        with db.engine.begin() as conn:
            if dialect == 'mysql':
                conn.execute(text(f'ALTER TABLE {table_name} MODIFY COLUMN {column_name} {column_type} NULL'))
            elif dialect == 'postgresql':
                conn.execute(text(f'ALTER TABLE {table_name} ALTER COLUMN {column_name} DROP NOT NULL'))
            elif dialect == 'sqlite':
                # SQLite não suporta ALTER COLUMN diretamente
                logger.warning(f'SQLite: não é possível alterar coluna {column_name} para NULL automaticamente')
                return
        logger.info('Coluna %s.%s alterada para permitir NULL', table_name, column_name)
    except Exception as e:
        logger.error(f'Erro ao alterar coluna {table_name}.{column_name} para NULL: {e}')


# Exporta o app para o Gunicorn
app = create_app()

if __name__ == '__main__':
    # Run application
    host = os.getenv('SERVER_HOST', '0.0.0.0')
    port = int(os.getenv('SERVER_PORT', 5000))
    debug = os.getenv('FLASK_DEBUG', 'True') == 'True'
    
    print(f'\n{"="*60}')
    print(f'LiveSun Comercial - Plataforma de Gestão Comercial e Financeira')
    print(f'Servidor rodando em: http://localhost:{port}')
    print(f'{"="*60}\n')
    
    app.run(host=host, port=port, debug=debug)
