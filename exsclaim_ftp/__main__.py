from datetime import datetime as dt, timezone as tz
from pathlib import Path
from typing import NamedTuple
from watchdog import events
from watchdog.observers import Observer

import hashlib
import granian
import os
import sqlite3


class FileInfo(NamedTuple):
	name: str
	mtime: dt
	size: int
	hash: str


def get_file_information(file: Path) -> FileInfo:
	stat = file.stat()
	mtime = dt.fromtimestamp(stat.st_mtime, tz=tz.utc)
	with open(file, "rb") as f:
		digest = hashlib.file_digest(f, "sha256").hexdigest()

	return FileInfo(file.name, mtime, stat.st_size, digest)


class Database:
	def __init__(self, file_path: Path, path_prefix: str = ""):
		self.conn = sqlite3.connect(":memory:")

		files: set[Path] = set(file_path.glob("*.*"))
		info = [get_file_information(file) for file in files]
		self._path_prefix = path_prefix

		cursor = self.conn.cursor()
		cursor.execute("CREATE TABLE IF NOT EXISTS file_information(name TEXT UNIQUE PRIMARY KEY NOT NULL, mtime TIMESTAMP WITH TIME ZONE, size INTEGER, hash TEXT);")
		cursor.executemany("INSERT INTO file_information VALUES (?, ?, ?, ?)", info)
		self.conn.commit()
		self._update_html()

	def _update_html(self):
		cursor = self.conn.cursor()
		cursor.execute("SELECT * FROM file_information ORDER BY mtime DESC, name, size")
		rows = cursor.fetchall()

		def parse_row(row: tuple) -> str:
			datetime = row[1].split("+")[0].replace(" ", "T") + "Z"
			mtime = f"{dt.fromisoformat(row[1]):%Y-%m-%d %I:%M:%S}"

			name_html = f"<a href=\"{self._path_prefix}/{row[0]}\">{row[0]}</a>"
			date_html = f"<time datetime=\"{datetime}\">{mtime}</time>"
			return f"\t\t\t<tr>\n\t\t\t\t<td>{name_html}</td>\n\t\t\t\t<td>{date_html}</td>\n\t\t\t\t<td>{row[2]:,}</td>\n\t\t\t\t<td>{row[3]}</td>\n\t\t\t</tr>\n"

		self._html = (
			"<!DOCTYPE html>\n<html lang=\"en\">\n" +
			"\t<head>\n" +
			"\t\t<title>EXSCLAIM FTP</title>\n" +
			"\t\t<style>\n" +
			"\t\t\ttd:not(:last-child) { padding-right: 3em;}\n" +
			"\t\t\ttable td:nth-child(3) { text-align: right;}\n" +
			"\t\t</style>\n" +
			"\t</head>\n" +
			"\t<body>\n" +
			"\t\t<table>\n\t\t\t<tr>\n\t\t\t\t<th>File Name</th>\n\t\t\t\t<th>Last Modified</th>\n\t\t\t\t<th>Size (bytes)</th>\n\t\t\t\t<th>SHA256</th>\n\t\t\t</tr>\n" +
			"".join(map(parse_row, rows)) +
			"\t\t</table>\n\t</body>\n</html>"
		)

	def add_file_information(self, info: Path | FileInfo):
		if isinstance(info, Path):
			info = get_file_information(info)

		cursor = self.conn.cursor()
		cursor.execute("INSERT INTO file_information VALUES (?, ?, ?, ?)", info)
		self.conn.commit()
		self._update_html()

	def update_file_information(self, info: Path | FileInfo):
		if isinstance(info, Path):
			info = get_file_information(info)

		cursor = self.conn.cursor()
		params = (info.mtime, info.size, info.hash, info.name)
		cursor.execute("UPDATE file_information SET mtime = ?, size = ?, hash = ? WHERE name = ?", params)
		self.conn.commit()
		self._update_html()

	def remove_file_information(self, info: Path | FileInfo):
		cursor = self.conn.cursor()
		cursor.execute("DELETE FROM file_information WHERE name = ?", (info.name,))
		self.conn.commit()
		self._update_html()

	def file_exists(self, file: str) -> bool:
		cursor = self.conn.cursor()
		cursor.execute("SELECT EXISTS (SELECT 1 FROM file_information WHERE name = ?)", (file,))
		results = cursor.fetchone()
		if isinstance(results, tuple):
			return results[0]
		return results

	def get_file_hash(self, file: str):
		cursor = self.conn.cursor()
		cursor.execute("SELECT hash FROM file_information WHERE name = ?", (file,))
		results = cursor.fetchone()
		if isinstance(results, tuple):
			return results[0]
		return results

	def __contains__(self, file: str) -> bool:
		return self.file_exists(file)

	@property
	def html(self) -> str:
		return self._html


class EventHandler(events.FileSystemEventHandler):
	def __init__(self, database: Database):
		self._database = database

	def base(self, event) -> FileInfo | None:
		if event.is_directory:
			return None

		return get_file_information(Path(event.src_path))

	def on_created(self, event: events.FileCreatedEvent | events.DirCreatedEvent):
		info = self.base(event)
		if info is None:
			return

		self._database.add_file_information(info)

	def on_modified(self, event: events.FileModifiedEvent | events.DirModifiedEvent):
		info = self.base(event)
		if info is None:
			return

		self._database.update_file_information(info)

	def on_deleted(self, event: events.FileModifiedEvent | events.DirModifiedEvent):
		self._database.update_file_information(Path(event.src_path))


class App:
	def __rsgi_init__(self, *args, **kwargs):
		self._observer = Observer()

		# Get base folder from env variables
		file_path = os.getenv("EXSCLAIM_FILE_PATH")
		if file_path is None:
			raise RuntimeError("EXSCLAIM_FILE_PATH not set.")

		file_path = Path(file_path).resolve()
		self._file_path = file_path

		self.path_prefix = os.getenv("GRANIAN_URL_PATH_PREFIX", "")
		if self.path_prefix:
			self.path_prefix = self.path_prefix.rstrip("/")

		# Create a watcher to update information when a file is updated
		self._database = Database(file_path, path_prefix=self.path_prefix)
		event_handler = EventHandler(self._database)
		self._observer.schedule(event_handler, file_path, recursive=False)
		self._observer.start()

	def __rsgi_del__(self, loop):
		loop.run_until_complete(self._cleanup())

	async def _cleanup(self):
		self._observer.stop()
		self._observer.join()

	async def __rsgi__(self, scope: granian._granian.RSGIHTTPScope, proto: granian._granian.RSGIHTTPProtocol):
		if scope.proto not in {"http", "https"}:
			return proto.response_str(
				status=405,
				headers=[
					("Content-Type", "text/plain"),
					("Server", "")
				],
				body="Only HTTP requests are allowed."
			)

		path = scope.path.replace(self.path_prefix, "")
		match path:
			case "/" | "":
				return proto.response_str(
					status=200,
					headers=[
						("Content-Type", "text/html"),
						("Server", "")
					],
					body=self._database.html
				)
			case "/healthcheck":
				return proto.response_str(
					status=200,
					headers=[
						("Content-Type", "text/html"),
						("Server", "")
					],
					body="Healthy."
				)
			case _:
				file = path.lstrip("/")
				full_path = (self._file_path / file).resolve()

				# Ensures that the file is in the database, the file currently exists, and the base directory is in
				# the fully resolved file that will be read
				if file not in self._database or not full_path.is_file() or self._file_path not in full_path.parents:
					return proto.response_empty(
						status=404,
						headers=[
							("Content-Type", "text/plain"),
							("Server", "")
						]
					)

				return proto.response_file(
					status=200,
					headers=[
						("ETag", f"\"{self._database.get_file_hash(file)}\""),
						("Server", "")
					],
					file=str(full_path)
				)


app = App()
if (trusted_hosts := os.getenv("GRANIAN_TRUSTED_HOSTS")) is not None:
	try:
		from granian.utils.proxies import wrap_rsgi_with_proxy_headers
	except ImportError:
		from functools import wraps as _wraps
		from granian.utils.proxies import _Forwarders

		class RSGIPyScope:
			def __init__(self, scope: granian._granian.RSGIHTTPScope, client: str, proto: str | None = None):
				self.scope = scope
				self.client = client
				self._proto = proto

			def __getattr__(self, name: str):
				if name == "client":
					return self.client
				elif name == "proto":
					return self._proto if self._proto is not None else self.scope.proto
				return getattr(self.scope, name)

		def wrap_rsgi_with_proxy_headers(app, trusted_hosts: list[str] | str = "127.0.0.1"):
			import ipaddress
			forwarders = _Forwarders(trusted_hosts)

			@_wraps(app)
			def wrapped(scope: granian._granian.RSGIHTTPScope, proto: granian._granian.RSGIHTTPProtocol):
				client_host, port = scope.client.split(":")

				if client_host in forwarders:
					headers = scope.headers
					if x_forwarded_for := headers.get("X-Forwarded-For"):
						if host := forwarders.get_client_host(x_forwarded_for):
							client_host = host
							scope_proto = scope.proto

							if x_forwarded_proto := headers.get("X-Forwarded-Proto"):
								if x_forwarded_proto in {"http", "https"}:
									scope_proto = x_forwarded_proto

							scope = RSGIPyScope(scope, f"{client_host}:{port}", scope_proto)

				return app(scope, proto)

			return wrapped

	app.__rsgi__ = wrap_rsgi_with_proxy_headers(app.__rsgi__, trusted_hosts)
