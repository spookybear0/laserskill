
from django.core.cache import cache
from django.apps import AppConfig
from asgiref.sync import async_to_sync
from .config import config
import os
import sys
import datetime
from django.db.backends.signals import connection_created
from django.dispatch import receiver
from psycopg.types.datetime import (
    DateDumper,
    DatetimeDumper,
    TimeDumper,
    TimedeltaDumper,
)

@receiver(connection_created)
def register_pypy_psycopg_adapters(sender, connection, **kwargs):
    if connection.vendor == "postgresql":
        adapters = connection.connection.adapters
        adapters.register_dumper(datetime.timedelta, TimedeltaDumper)
        adapters.register_dumper(datetime.date, DateDumper)
        adapters.register_dumper(datetime.datetime, DatetimeDumper)
        adapters.register_dumper(datetime.time, TimeDumper)

async def startup_async():
    from laserskill.tdf import download_legacy_tdf, download_tdfs, mass_parse_tdfs
    #await download_tdfs(site_id="4-19", game_type="sm5")
    #await mass_parse_tdfs(dont_skip=True, ski

def startup():
    pass

class LaserSkillConfig(AppConfig):
    name = "laserskill"

    def ready(self):
        if os.environ.get("RUN_MAIN") == "true" or not os.environ.get("RUN_MAIN") and "runserver" in sys.argv:
            startup()
            async_to_sync(startup_async)()
        import laserskill.tasks # import tasks to register them with django-tasks-db