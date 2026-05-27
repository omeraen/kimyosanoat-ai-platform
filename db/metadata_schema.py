from importlib.resources import files

METADATA_SCHEMA = (files("db") / "ddl.sql").read_text(encoding="utf-8")
