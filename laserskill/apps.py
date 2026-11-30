
from django.core.cache import cache
from django.apps import AppConfig
from asgiref.sync import async_to_sync
from .config import config
import os
import sys
import datetime
import psycopg
from django.db.backends.signals import connection_created
from django.dispatch import receiver
from psycopg.types.datetime import (
    DateDumper,
    DatetimeDumper,
    DatetimeNoTzDumper,
    IntervalDumper,
    TimeDumper,
    TimeNoTzDumper,
)

class PyPyDatetimeDumper(DatetimeDumper):
    def dump(self, obj: datetime.datetime) -> bytes:
        if obj.tzinfo is None:
            return DatetimeNoTzDumper(self.cls, self._context).dump(obj)
        return super().dump(obj)

class PyPyTimeDumper(TimeDumper):
    def dump(self, obj: datetime.time) -> bytes:
        if obj.tzinfo is None:
            return TimeNoTzDumper(self.cls, self._context).dump(obj)
        return super().dump(obj)

@receiver(connection_created)
def register_pypy_psycopg_adapters(sender, connection, **kwargs):
    if connection.vendor == "postgresql":
        adapters = connection.connection.adapters
        adapters.register_dumper(datetime.timedelta, IntervalDumper)
        adapters.register_dumper(datetime.date, DateDumper)
        adapters.register_dumper(datetime.datetime, PyPyDatetimeDumper)
        adapters.register_dumper(datetime.time, PyPyTimeDumper)

async def startup_async():
    from laserskill.tdf import download_legacy_tdf, download_tdfs, mass_parse_tdfs
    #await download_tdfs(site_id="4-19", game_type="sm5")
    #await mass_parse_tdfs(dont_skip=True, ski

def startup():
    from laserskill.tdf import import_tdfs_task
    #import_tdfs_task()
        


class LaserSkillConfig(AppConfig):
    name = "laserskill"

    def ready(self):
        if os.environ.get("RUN_MAIN") == "true" or not os.environ.get("RUN_MAIN") and "runserver" in sys.argv:
            startup()
            async_to_sync(startup_async)()