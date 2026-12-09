"""Service configuration from environment variables, with strict production validation."""
import json, os
from dataclasses import dataclass, field

from ..personas import active_from_env


class ServiceConfigError(RuntimeError):
    pass


def _csv(name):
    return [x.strip() for x in os.getenv(name, '').split(',') if x.strip()]


@dataclass
class ServiceSettings:
    mode: str = 'referral'                 # 'referral' (default, matches the website) or 'full'
    env: str = 'development'
    dev: bool = False                      # in-memory outbox + /dev endpoints. Never in production
    verify_token: str = ''                 # WhatsApp webhook verification token (you choose it)
    app_secret: str = ''                   # Meta app secret: verifies X-Hub-Signature-256
    wa_token: str = ''                     # WhatsApp Cloud API access token
    wa_phone_number_id: str = ''
    graph_version: str = 'v21.0'           # check Meta's current Graph API version before launch
    reopen_template: str = ''              # approved template used when the 24 hour window is closed
    admin_token: str = ''
    form_secret: str = ''                  # signs traveler-form links (full mode only)
    public_base_url: str = ''              # https://api.lawitravel.com
    forms_base_url: str = ''               # where the traveler form page lives (full mode only)
    cors_origins: list = field(default_factory=list)
    alert_webhook_url: str = ''            # Slack-compatible URL for designer alerts (no traveler details)
    lead_webhook_url: str = ''             # where consented leads are POSTed (email service, CRM, Zapier)
    rate_limit_per_min: int = 20
    default_market: str = 'A'
    ad_markets: dict = field(default_factory=dict)   # click-to-WhatsApp ad source_id -> 'A'|'B'|'C'
    case_number: int = 1
    travelpayouts_token: str = ''          # Travelpayouts Data API token (optional: without it we give search links, no prices)
    travelpayouts_marker: str = ''         # your affiliate marker, embedded in every tracked link
    datv_watchlist_path: str = ''          # JSON {"LHR": ["nigerian", ...]} of nationalities YOU verified need a transit visa
    web_rate_limit_per_min: int = 30
    max_body_bytes: int = 1_000_000
    llm: str = 'off'                       # off | answer | full. 'answer' = Claude answers traveler questions (full is the same in this release)
    anthropic_api_key: str = ''
    llm_model: str = 'claude-sonnet-5-5'
    active_personas: tuple = ('kito',)     # personas allowed to speak; the rest stay dormant until their launch gate is met

    @property
    def production(self):
        return self.env == 'production'

    @classmethod
    def from_env(cls):
        e = os.getenv
        try:
            ad = json.loads(e('LAWI_AD_MARKETS', '{}') or '{}')
        except json.JSONDecodeError as ex:
            raise ServiceConfigError(f'LAWI_AD_MARKETS must be JSON: {ex}')
        s = cls(mode=e('LAWI_MODE', 'referral'), env=e('LAWI_ENV', 'development').lower(), dev=e('LAWI_DEV', '') == '1',
                verify_token=e('WHATSAPP_VERIFY_TOKEN', ''), app_secret=e('WHATSAPP_APP_SECRET', ''),
                wa_token=e('WHATSAPP_ACCESS_TOKEN', ''), wa_phone_number_id=e('WHATSAPP_PHONE_NUMBER_ID', ''),
                graph_version=e('WHATSAPP_GRAPH_VERSION', 'v21.0'), reopen_template=e('WHATSAPP_REOPEN_TEMPLATE', ''),
                admin_token=e('LAWI_ADMIN_TOKEN', ''), form_secret=e('LAWI_FORM_SECRET', ''),
                public_base_url=e('LAWI_PUBLIC_BASE_URL', '').rstrip('/'), forms_base_url=e('LAWI_FORMS_BASE_URL', '').rstrip('/'),
                cors_origins=_csv('LAWI_CORS_ORIGINS'), alert_webhook_url=e('LAWI_ALERT_WEBHOOK_URL', ''),
                lead_webhook_url=e('LAWI_LEAD_WEBHOOK_URL', ''), rate_limit_per_min=int(e('LAWI_RATE_LIMIT_PER_MIN', 20)),
                default_market=e('LAWI_DEFAULT_MARKET', 'A'), ad_markets=ad, case_number=int(e('LAWI_CASE_NUMBER', 1)),
                travelpayouts_token=e('TRAVELPAYOUTS_TOKEN', ''), travelpayouts_marker=e('TRAVELPAYOUTS_MARKER', ''),
                datv_watchlist_path=e('LAWI_DATV_WATCHLIST', ''), web_rate_limit_per_min=int(e('LAWI_WEB_RATE_LIMIT_PER_MIN', 30)),
                llm=e('LAWI_LLM', 'off').strip().lower() or 'off', anthropic_api_key=e('ANTHROPIC_API_KEY', ''),
                llm_model=e('LAWI_LLM_MODEL', 'claude-sonnet-5-5'), active_personas=active_from_env(e('LAWI_ACTIVE_PERSONAS', '')))
        s.validate()
        return s

    def validate(self):
        errs = []
        if self.mode not in ('referral', 'full'): errs.append("LAWI_MODE must be 'referral' or 'full'")
        if self.default_market not in ('A', 'B', 'C'): errs.append('LAWI_DEFAULT_MARKET must be A, B or C')
        if any(v not in ('A', 'B', 'C') for v in self.ad_markets.values()): errs.append('LAWI_AD_MARKETS values must be A, B or C')
        if self.llm not in ('off', 'answer', 'full'): errs.append("LAWI_LLM must be off, answer or full")
        if self.llm != 'off' and not self.anthropic_api_key: errs.append('ANTHROPIC_API_KEY is required when LAWI_LLM is not off')
        if self.production:
            if self.dev: errs.append('LAWI_DEV must not be set in production')
            for name, val in (('WHATSAPP_VERIFY_TOKEN', self.verify_token), ('WHATSAPP_APP_SECRET', self.app_secret),
                              ('WHATSAPP_ACCESS_TOKEN', self.wa_token), ('WHATSAPP_PHONE_NUMBER_ID', self.wa_phone_number_id)):
                if not val: errs.append(f'{name} is required in production')
            if len(self.admin_token) < 24: errs.append('LAWI_ADMIN_TOKEN must be at least 24 characters in production')
            if not self.public_base_url.startswith('https://'): errs.append('LAWI_PUBLIC_BASE_URL must be https in production')
            if self.mode == 'referral' and not self.lead_webhook_url: errs.append('LAWI_LEAD_WEBHOOK_URL is required in referral mode (it delivers leads to operators)')
            if self.mode == 'full':
                if len(self.form_secret) < 32: errs.append('LAWI_FORM_SECRET must be at least 32 characters in full mode')
                if not self.forms_base_url.startswith('https://'): errs.append('LAWI_FORMS_BASE_URL must be https in full mode')
        if errs:
            raise ServiceConfigError('; '.join(errs))
