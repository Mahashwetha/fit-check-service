import os
import tempfile

# usage counters (usage.py) go to a throwaway SQLite file, never usage.db in the repo
os.environ.setdefault('USAGE_DB_PATH', os.path.join(tempfile.mkdtemp(prefix='fitcheck-usage-'), 'usage.db'))
os.environ.pop('UPSTASH_REDIS_REST_URL', None)
os.environ.pop('STATS_TOKEN', None)
