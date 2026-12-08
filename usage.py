"""Anonymous usage counters that survive restarts.

Only daily counts are kept: checks, translations and errors, split by client
(extension / web / api), result language, own key vs shared key, and the job
site (host name only). Never the resume, job text, result, URL path or API key.

Daily unique users: each IP is turned into a one-way hash with a salt that
changes every day, and only the count of distinct hashes is kept. The same
person on two days can't be linked, and no IP is stored.

Storage:
- Upstash Redis (free tier) when UPSTASH_REDIS_REST_URL and UPSTASH_REDIS_REST_TOKEN
  are set: survives restarts and redeploys on Render's free plan.
- Otherwise a local SQLite file (USAGE_DB_PATH, default usage.db): fine for local
  runs; on Render's free plan it is wiped on every redeploy.

Logging never breaks a request: errors are swallowed and writes run in a thread.
"""

import hashlib
import hmac
import os
import secrets
import sqlite3
import threading
from datetime import date, timedelta
from urllib.parse import urlparse

import requests

_SECRET = (os.environ.get('USAGE_SECRET') or secrets.token_hex(16)).encode()
_lock = threading.Lock()
SYNC = False  # tests: write before returning


def _day(d: date = None) -> str:
    return (d or date.today()).isoformat()


def _user_hash(ip: str, day: str) -> str:
    salt = hmac.new(_SECRET, day.encode(), hashlib.sha256).digest()  # a new salt every day
    return hmac.new(salt, (ip or '').encode(), hashlib.sha256).hexdigest()[:16]


def site_of(url: str) -> str:
    host = (urlparse(url or '').hostname or '').lower()
    return host[4:] if host.startswith('www.') else host


def client_of(origin: str, path: str) -> str:
    if (origin or '').startswith('chrome-extension://'):
        return 'extension'
    return 'api' if path.endswith('/json') else 'web'


# ── Backends ──────────────────────────────────────────────────────────────────

class _Upstash:
    def __init__(self, url, token):
        self.url = url.rstrip('/')
        self.headers = {'Authorization': f'Bearer {token}'}

    def _pipe(self, cmds):
        r = requests.post(self.url + '/pipeline', headers=self.headers, json=cmds, timeout=5)
        r.raise_for_status()
        return [x.get('result') for x in r.json()]

    def record(self, day, fields, user):
        cmds = [['HINCRBY', f'fc:day:{day}', f, 1] for f in fields]
        cmds += [['HINCRBY', 'fc:total', f, 1] for f in fields]
        cmds.append(['SADD', 'fc:days', day])
        if user:
            cmds.append(['PFADD', f'fc:users:{day}', user])
        self._pipe(cmds)

    def read(self, days):
        cmds = [['HGETALL', f'fc:day:{d}'] for d in days] + [['PFCOUNT', f'fc:users:{d}'] for d in days]
        cmds += [['HGETALL', 'fc:total'], ['SCARD', 'fc:days']]
        res = self._pipe(cmds)
        n = len(days)

        def as_dict(flat):
            flat = flat or []
            return {flat[i]: int(flat[i + 1]) for i in range(0, len(flat), 2)}

        per_day = {d: (as_dict(res[i]), int(res[n + i] or 0)) for i, d in enumerate(days)}
        return per_day, as_dict(res[2 * n]), int(res[2 * n + 1] or 0)


class _Sqlite:
    def __init__(self, path):
        self.path = path
        with self._db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS counts (day TEXT, field TEXT, n INTEGER, PRIMARY KEY (day, field))')
            db.execute('CREATE TABLE IF NOT EXISTS users (day TEXT, h TEXT, PRIMARY KEY (day, h))')

    def _db(self):
        return sqlite3.connect(self.path, timeout=5)

    def record(self, day, fields, user):
        with self._db() as db:
            for f in fields:
                db.execute('INSERT INTO counts VALUES (?, ?, 1) ON CONFLICT(day, field) DO UPDATE SET n = n + 1',
                           (day, f))
            if user:
                db.execute('INSERT OR IGNORE INTO users VALUES (?, ?)', (day, user))

    def read(self, days):
        with self._db() as db:
            per_day = {}
            for d in days:
                c = dict(db.execute('SELECT field, n FROM counts WHERE day = ?', (d,)).fetchall())
                u = db.execute('SELECT COUNT(*) FROM users WHERE day = ?', (d,)).fetchone()[0]
                per_day[d] = (c, u)
            total = dict(db.execute('SELECT field, SUM(n) FROM counts GROUP BY field').fetchall())
            ndays = db.execute('SELECT COUNT(DISTINCT day) FROM counts').fetchone()[0]
        return per_day, total, ndays


def _backend():
    url, token = os.environ.get('UPSTASH_REDIS_REST_URL'), os.environ.get('UPSTASH_REDIS_REST_TOKEN')
    if url and token:
        return _Upstash(url, token)
    return _Sqlite(os.environ.get('USAGE_DB_PATH', 'usage.db'))


_store = None


def store():
    global _store
    if _store is None:
        _store = _backend()
    return _store


def backend_name() -> str:
    return 'upstash' if isinstance(store(), _Upstash) else 'sqlite'


# ── Public API ────────────────────────────────────────────────────────────────

def fields_for(event: str, client: str = '', lang: str = '', own_key: bool = False, site: str = '') -> list:
    """Counter names for one event ('check', 'translate' or 'error')."""
    out = [event]
    if client:
        out.append(f'{event}:client:{client}')
    if event == 'check':
        out.append(f'check:lang:{lang or "en"}')
        out.append('check:key:own' if own_key else 'check:key:shared')
        if site:
            out.append(f'check:site:{site}')
    return out


def record(event: str, ip: str = '', client: str = '', lang: str = '', own_key: bool = False,
           site: str = '', sync: bool = False) -> None:
    day = _day()
    fields = fields_for(event, client, lang, own_key, site)
    user = _user_hash(ip, day) if ip and event in ('check', 'translate') else ''

    def write():
        try:
            with _lock:
                store().record(day, fields, user)
        except Exception:
            pass  # usage counts must never break a fit check

    if sync or SYNC:
        write()
    else:
        threading.Thread(target=write, daemon=True).start()


def summary(last_days: int = 30) -> dict:
    today = date.today()
    days = [_day(today - timedelta(days=i)) for i in range(last_days)]
    per_day, total, active_days = store().read(days)
    daily = [{'date': d, 'checks': c.get('check', 0), 'translations': c.get('translate', 0),
              'errors': c.get('error', 0), 'users': u}
             for d, (c, u) in per_day.items() if c or u]

    def group(prefix):
        return {k[len(prefix):]: v for k, v in sorted(total.items(), key=lambda kv: -kv[1]) if k.startswith(prefix)}

    return {
        'storage': backend_name(),
        'all_time': {
            'checks': total.get('check', 0),
            'translations': total.get('translate', 0),
            'errors': total.get('error', 0),
            'active_days': active_days,
            'by_client': group('check:client:'),
            'by_lang': group('check:lang:'),
            'by_key': group('check:key:'),
            'by_site': group('check:site:'),
        },
        f'last_{last_days}_days': {
            'checks': sum(x['checks'] for x in daily),
            'users_summed_daily': sum(x['users'] for x in daily),
            'peak_daily_users': max((x['users'] for x in daily), default=0),
            'daily': daily,
        },
    }
