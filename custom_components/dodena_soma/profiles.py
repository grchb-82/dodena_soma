"""Profile ownership, exclusive data-source claims and per-profile runtimes.

The hub serializes profile selection, configuration and background actions.
A runtime never changes its database scope. Admins manage connections; members
can only use their assigned profile. HA entity permissions outside SOMA apply
separately.
"""
import asyncio
import logging
import re
import secrets
from uuid import uuid4

from homeassistant.helpers import entity_registry as er
from homeassistant.loader import async_get_integration

from . import database as db
from .const import DOMAIN
from .model_io import load
from .runtime import Runtime
from .services import register_profile_webhook, unregister_profile_webhook

_LOGGER = logging.getLogger(__name__)
MAX_PROFILES = 32
PUBLISH = 'input_boolean.fitness_soma_publish'
GARMIN_WEIGHT = 'input_text.fitness_soma_garmin_weight'
YAZIO_ENTRY = 'input_text.fitness_soma_yazio_entry'


class AccessDenied(ValueError):
    """No profile has been assigned or access is forbidden."""


def active_user(user):
    return bool(user and user.is_active and not user.system_generated)


def personal_setting(key):
    """Ordinary users may edit model parameters, not external connections."""
    return key in load('settings') and not (
        key.startswith('input_text.') or key.startswith('input_boolean.fitness_soma_'))


class ProfileHub:
    def __init__(self, hass, entry, engine, sample_ids):
        self.hass = hass
        self.entry = entry
        self.engine = engine
        self.sample_ids = sample_ids
        self.lock = asyncio.Lock()
        self.profiles = {}
        self.runtimes = {}
        self.registered_tokens = set()
        self.closed = False
        self.garmin_version = ''

    async def run(self, fn, *args):
        return await self.hass.async_add_executor_job(fn, *args)

    async def start(self):
        try:
            integration = await async_get_integration(self.hass,'garmin_connect')
            self.garmin_version = str(integration.version or '')
        except Exception:
            self.garmin_version = ''
        for profile in await self.run(db.profiles, self.engine):
            pid = profile['profile_id']
            self.profiles[pid] = profile
            runtime = Runtime(self.hass, self.entry, db.ProfileScope(self.engine, pid),
                              self.sample_ids, self)
            self.runtimes[pid] = runtime
            await runtime.prepare()
        # Load all ownership/connection data before allowing any source read.
        for runtime in self.runtimes.values():
            await self.refresh_one(runtime)
        for profile in self.profiles.values():
            self.register_token(profile)

    @property
    def legacy(self):
        return self.runtimes[db.LEGACY]

    def register_token(self, profile):
        token = profile['webhook_token']
        register_profile_webhook(self.hass, self, profile['profile_id'], token)
        self.registered_tokens.add(token)

    def unregister_token(self, token):
        if token in self.registered_tokens:
            unregister_profile_webhook(self.hass, token)
            self.registered_tokens.remove(token)

    def accessible(self, user):
        if not active_user(user):
            return []
        return [p for p in self.profiles.values()
                if user.is_admin or p['user_id'] == user.id]

    def resolve(self, user, requested=''):
        allowed = self.accessible(user)
        if not allowed or self.closed:
            raise AccessDenied('Kein SOMA-Profil zugeordnet oder Zugriff nicht erlaubt.')
        if not requested:
            own = next((p for p in allowed if p['user_id'] == user.id), None)
            legacy = next((p for p in allowed if p['profile_id'] == db.LEGACY), None)
            requested = (own or legacy or allowed[0])['profile_id']
        if not any(p['profile_id'] == requested for p in allowed):
            raise AccessDenied('Kein SOMA-Profil zugeordnet oder Zugriff nicht erlaubt.')
        return self.runtimes[requested]

    def public_profiles(self, user):
        return [{'id':p['profile_id'],'name':p['name'],
                 **({'user_id':p['user_id']} if user.is_admin else {})}
                for p in self.accessible(user)]

    def claims(self, runtime, *, settings=None, mapping=None, activity_entry=None):
        """Reserve entity IDs and their provider accounts as an exclusive set."""
        settings = runtime.settings if settings is None else settings
        mapping = runtime.mapping if mapping is None else mapping
        selected = runtime.activity_entry if activity_entry is None else activity_entry
        entities = {v for v in mapping.values() if v}
        entities |= {v for k,v in settings.items() if isinstance(v,str) and v.startswith('sensor.')}
        claims = {('entity', e) for e in entities}
        if selected:
            claims.add(('garmin_connect', selected))
        if settings.get(YAZIO_ENTRY):
            claims.add(('yazio', settings[YAZIO_ENTRY]))
        registry = er.async_get(self.hass)
        for entity in entities:
            record = registry.async_get(entity)
            if record and record.platform in ('garmin_connect','yazio','withings') and record.config_entry_id:
                claims.add((record.platform, record.config_entry_id))
        return claims

    @property
    def garmin_multi_upload(self):
        # Multi-account targeting was restored in 3.0.3. Fail closed on
        # older, prerelease, unrecognized or new-major provider versions.
        match = re.fullmatch(r'3\.0\.(\d+)',self.garmin_version)
        return bool(match and int(match.group(1))>=3)

    def conflicts(self, runtime, **candidate):
        claims = self.claims(runtime, **candidate)
        others = set()
        for other in self.runtimes.values():
            if other is not runtime:
                others.update(self.claims(other))
        conflicts = claims & others
        for domain in ('garmin_connect','yazio','withings'):
            accounts = {c for c in claims if c[0]==domain}
            if len(accounts)>1:
                conflicts |= accounts
        return conflicts

    def validate_change(self, runtime, **candidate):
        # Permit a sequence of repairs to existing conflicts, never new claims.
        if self.conflicts(runtime, **candidate) - self.conflicts(runtime):
            raise ValueError('Datenquelle oder Anbieter-Konto wird bereits anderweitig verwendet. Pro Anbieter ist nur ein Konto je Profil zulässig.')
        new = self.claims(runtime, **candidate) - self.claims(runtime)
        registry = er.async_get(self.hass)
        for kind, value in new:
            if kind == 'entity':
                record = registry.async_get(value)
                if record and record.platform == DOMAIN:
                    raise ValueError('SOMA-Sensoren dürfen nicht als Datenquelle dienen.')
            elif kind in ('garmin_connect','yazio','withings'):
                if value not in {e.entry_id for e in self.hass.config_entries.async_entries(kind)}:
                    raise ValueError('Datenquellenkonto nicht verfügbar.')

    def assert_clear(self, runtime):
        if self.conflicts(runtime):
            runtime.source_conflict = True
            raise ValueError('Datenquellenkonflikt. Ein Administrator muss die Zuordnungen prüfen.')
        runtime.source_conflict = False

    async def refresh_one(self, runtime):
        try:
            self.assert_clear(runtime)
            await runtime.refresh()
        except Exception:
            runtime.last_success = None
            if runtime.source_conflict:
                runtime.values = {}
                runtime.calendar = []
            _LOGGER.warning('SOMA profile refresh unavailable')

    async def tick(self):
        if self.lock.locked():
            return  # do not accumulate overlapping scheduled refreshes
        async with self.lock:
            if self.closed:
                return
            for runtime in self.runtimes.values():
                await self.refresh_one(runtime)
                try:
                    self.assert_clear(runtime)
                    await runtime.sync.process()
                except Exception:
                    _LOGGER.warning('SOMA profile synchronization unavailable')

    async def user_options(self):
        return [{'id':u.id,'name':u.name or u.id}
                for u in await self.hass.auth.async_get_users() if active_user(u)]

    async def validate_owner(self, user_id, exclude=None):
        if user_id in ('', None):
            return None
        if not isinstance(user_id,str) or len(user_id)>128:
            raise ValueError('Ungültiger HA-Benutzer.')
        user = await self.hass.auth.async_get_user(user_id)
        if not active_user(user):
            raise ValueError('Aktiven HA-Benutzer auswählen.')
        if any(p['user_id']==user_id and p['profile_id']!=exclude for p in self.profiles.values()):
            raise ValueError('Dieser HA-Benutzer hat bereits ein SOMA-Profil.')
        return user_id

    @staticmethod
    def name(value):
        if not isinstance(value,str) or not 1 <= len(value.strip()) <= 80:
            raise ValueError('Profilname (1–80 Zeichen) erforderlich.')
        return value.strip()

    async def create(self, name, user_id):
        if len(self.profiles)>=MAX_PROFILES:
            raise ValueError('Maximal 32 SOMA-Profile.')
        profile = {'profile_id':uuid4().hex,'name':self.name(name),
                   'user_id':await self.validate_owner(user_id),
                   'webhook_token':secrets.token_urlsafe(32)}
        await self.run(db.create_profile, self.engine, profile)
        pid = profile['profile_id']
        runtime = Runtime(self.hass, self.entry, db.ProfileScope(self.engine,pid),self.sample_ids,self)
        await runtime.prepare()
        self.profiles[pid] = profile
        self.runtimes[pid] = runtime
        await self.refresh_one(runtime)
        self.register_token(profile)
        return pid

    async def bind(self, pid, name, user_id):
        profile = self.profiles.get(pid)
        if not profile:
            raise ValueError('Profil nicht gefunden.')
        name = self.name(name)
        user_id = await self.validate_owner(user_id, pid)
        old_token = profile['webhook_token']
        # First assignment does not break the existing legacy sender. After
        # revocation, rotate the secret; no old owner can submit to the profile.
        token = secrets.token_urlsafe(32) if profile['user_id'] and profile['user_id'] != user_id else old_token
        await self.run(db.bind_profile,self.engine,pid,name,user_id,token)
        profile.update(name=name,user_id=user_id,webhook_token=token)
        if token != old_token:
            self.unregister_token(old_token)
            self.register_token(profile)

    async def ingest_token(self, pid, token, payload):
        async with self.lock:
            profile = self.profiles.get(pid)
            if self.closed or not profile or not secrets.compare_digest(profile['webhook_token'],token):
                raise AccessDenied('Webhook nicht verfügbar.')
            runtime = self.runtimes[pid]
            self.assert_clear(runtime)
            return await runtime.ingest(payload)

    async def close(self):
        async with self.lock:
            self.closed = True
            for token in list(self.registered_tokens):
                self.unregister_token(token)
            for runtime in self.runtimes.values():
                await runtime.close()
            await self.run(self.engine.dispose)
