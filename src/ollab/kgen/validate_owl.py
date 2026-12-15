"""HermiT consistency checks through owlready2, using local OWL files only.

``owlready2.onto_path`` is pointed at the ontology directory before loading.
The requested file is loaded with ``only_local=True``. rdflib records each
``owl:imports`` IRI, and this module loads the matching ``{name}.owl`` from
the catalog into the same world. That second step is required for Wine:
its ontology uses ``rdf:about=""``, and owlready2 stores the import on a
different node, so HermiT would not see Food if we relied on owlready2's
import list. No URL is opened.

Owlready2 also opens an import from ``onto_path`` while loading the parent.
That read sees the raw file, so an import that is already loaded is parsed
again from the corrected stream. rdflib parsing elsewhere does not follow
``owl:imports``. HermiT does, through this catalog.
"""

from __future__ import annotations

import io
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from contextlib import contextmanager, suppress
from pathlib import Path

from owlready2 import OwlReadyInconsistentOntologyError, World, sync_reasoner_hermit
from pydantic import BaseModel, ConfigDict
from rdflib import Graph

from ollab.core.ontology import load_ontology

_NOTHING = "http://www.w3.org/2002/07/owl#Nothing"
_ERROR_LIMIT = 4000
VALIDATION_TIMEOUT_ERROR = "validation_timeout"
# owlready2 joins xml:base and "#Name" by concatenation. A base that already
# ends in "#" becomes "ns##Name". The attribute value loses that final "#";
# the file on disk is not edited.
_XML_BASE_TRAILING_HASH = re.compile(
    rb"""(?P<attr>xml:base\s*=\s*)(?P<quote>["'])(?P<body>[^"']*)#(?P=quote)"""
)


class ConsistencyReport(BaseModel):
    """Result of one HermiT run.

    ``consistent`` is true or false when HermiT finishes. It is null when the
    reasoner process fails. ``error`` is set only in that failure case.
    An inconsistent ontology is a finished run, so ``error`` stays null.
    A run that exceeds ``validation_timeout_s`` has ``consistent`` null and
    ``error`` equal to ``"validation_timeout"``.
    """

    model_config = ConfigDict(frozen=True)

    consistent: bool | None
    unsatisfiable_classes: tuple[str, ...]
    error: str | None
    reasoner: str = "HermiT"


@contextmanager
def local_catalog(*directories: Path):
    """Temporarily replace ``owlready2.onto_path`` with local directories."""
    import owlready2

    previous = list(owlready2.onto_path)
    owlready2.onto_path.clear()
    for directory in directories:
        resolved = str(directory.resolve())
        if resolved not in owlready2.onto_path:
            owlready2.onto_path.append(resolved)
    try:
        yield
    finally:
        owlready2.onto_path.clear()
        owlready2.onto_path.extend(previous)


def load_local_world(path: Path, *, catalog: Sequence[Path] | None = None) -> World:
    """Load ``path`` and its local imports into a fresh world.

    The catalog defaults to the file's parent directory, which is where
    ``food.owl`` sits next to ``wine.owl``. Import IRIs are taken from the
    rdflib reading of each file and resolved to ``{name}.owl`` in the catalog.
    Owlready2 does not attach Wine's ``owl:imports`` to the ontology node
    (``rdf:about=""``), so this function loads those files itself.
    """
    source = path.resolve()
    directories = list(catalog) if catalog is not None else [source.parent]
    world = World()
    with local_catalog(*directories):
        _load_file(world, source, directories, set())
    return world


def check_consistency(
    path: Path,
    individuals_turtle: str | None = None,
    *,
    catalog: Sequence[Path] | None = None,
    timeout_s: float | None = None,
) -> ConsistencyReport:
    """Run HermiT on ``path`` plus optional Turtle individuals.

    Individuals are parsed with rdflib and added as RDF/XML in the same world.
    A Turtle syntax error is reported in ``error`` and does not start HermiT.

    With ``timeout_s`` the whole validation (HermiT and the class read) runs in
    a child process. If it is not done in time, the child and its Java
    processes are killed and the report has ``consistent`` null and
    ``error`` ``"validation_timeout"``. Without it, the work runs in-process.
    """
    if timeout_s is None:
        return _check_in_process(path, individuals_turtle, catalog)
    return _check_in_child(path, individuals_turtle, catalog, timeout_s)


def _check_in_process(
    path: Path, individuals_turtle: str | None, catalog: Sequence[Path] | None
) -> ConsistencyReport:
    source = path.resolve()
    directories = list(catalog) if catalog is not None else [source.parent]
    world = World()
    try:
        with local_catalog(*directories):
            _load_file(world, source, directories, set())
            if individuals_turtle is not None:
                _add_individuals(world, individuals_turtle)
            sync_reasoner_hermit(world, debug=0)
    except OwlReadyInconsistentOntologyError:
        return ConsistencyReport(consistent=False, unsatisfiable_classes=(), error=None)
    except Exception as exc:
        return _failed(exc)
    try:
        unsatisfiable = _unsatisfiable_classes(world)
    except Exception as exc:  # includes RecursionError from a cyclic class graph
        return _failed(exc)
    return ConsistencyReport(consistent=True, unsatisfiable_classes=unsatisfiable, error=None)


def _check_in_child(
    path: Path,
    individuals_turtle: str | None,
    catalog: Sequence[Path] | None,
    timeout_s: float,
) -> ConsistencyReport:
    request = json.dumps(
        {
            "path": str(path.resolve()),
            "turtle": individuals_turtle,
            "catalog": None if catalog is None else [str(item) for item in catalog],
        }
    )
    with tempfile.TemporaryDirectory(prefix="ollab-validate-") as directory:
        result = Path(directory) / "report.json"
        process = subprocess.Popen(
            [sys.executable, "-m", "ollab.kgen._validate_worker", str(result)],
            stdin=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            start_new_session=os.name != "nt",
        )
        try:
            process.communicate(request, timeout=timeout_s)
        except subprocess.TimeoutExpired:
            _kill_tree(process)
            return ConsistencyReport(
                consistent=None, unsatisfiable_classes=(), error=VALIDATION_TIMEOUT_ERROR
            )
        except BaseException:
            _kill_tree(process)
            raise
        if process.returncode == 0 and result.is_file():
            return ConsistencyReport.model_validate_json(result.read_text(encoding="utf-8"))
        return ConsistencyReport(
            consistent=None,
            unsatisfiable_classes=(),
            error=f"validation_process_failed: exit code {process.returncode}",
        )


def _kill_tree(process: subprocess.Popen) -> None:
    """Kill ``process`` and every child it started, then reap it."""
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            capture_output=True,
            check=False,
        )
    else:
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    process.kill()
    process.wait()


def _load_file(world: World, source: Path, directories: Sequence[Path], seen: set[Path]) -> None:
    """Load one file, then every ``owl:imports`` target found on disk.

    ``Ontology.load`` also reads imports from ``onto_path`` by itself, using
    the raw file. For Wine that happens before this function reaches Food, so
    Food is already loaded with the doubled-hash IRIs. Passing ``reload``
    replaces that graph with the corrected stream. A later import of a file
    this function has already loaded is left as it is.
    """
    resolved = source.resolve()
    if resolved in seen:
        return
    seen.add(resolved)
    header = load_ontology(resolved)
    iri = header.iri or f"http://ollab.local/file/{resolved.stem}"
    onto = world.get_ontology(iri)
    onto.load(
        fileobj=_owlready_stream(resolved),
        only_local=True,
        reload=onto.loaded,
    )
    for imported in header.imports:
        _load_file(world, _find_import(imported, directories), directories, seen)


def _owlready_stream(source: Path) -> io.BytesIO:
    """Return RDF/XML bytes for owlready2.

    Turtle fixtures are serialized to RDF/XML. OWL and RDF files keep their
    original bytes except for one in-memory edit: a trailing ``#`` on
    ``xml:base`` is removed. Owlready2 resolves ``rdf:ID="Name"`` and
    ``rdf:about="#Name"`` by appending ``#Name`` to ``xml:base``. Wine and
    Food use an ``xml:base`` that already ends in ``#``, so the parser stores
    ``ns##Name``. rdflib, following RFC 3986, replaces the fragment and stores
    ``ns#Name``. The vendored file is not modified.
    """
    if source.suffix.lower() in {".ttl", ".turtle"}:
        graph = Graph()
        graph.parse(source, format="turtle")
        payload = graph.serialize(format="xml")
        raw = payload.encode("utf-8") if isinstance(payload, str) else payload
    else:
        raw = source.read_bytes()
    return io.BytesIO(_strip_xml_base_hash(raw))


def _strip_xml_base_hash(raw: bytes) -> bytes:
    """Drop a final ``#`` from each ``xml:base`` value in an RDF/XML document."""

    def _replace(match: re.Match[bytes]) -> bytes:
        quote = match.group("quote")
        return match.group("attr") + quote + match.group("body") + quote

    return _XML_BASE_TRAILING_HASH.sub(_replace, raw)


def _find_import(iri: str, directories: Sequence[Path]) -> Path:
    name = iri.rstrip("#/").rsplit("/", 1)[-1]
    for directory in directories:
        for candidate in (
            directory / f"{name}.owl",
            directory / f"{name}.rdf",
            directory / f"{name}.ttl",
            directory / name,
        ):
            if candidate.is_file():
                return candidate.resolve()
    raise FileNotFoundError(f"no local ontology file for import {iri}")


def _add_individuals(world: World, turtle: str) -> None:
    graph = Graph()
    try:
        graph.parse(data=turtle, format="turtle")
    except Exception as exc:
        raise ValueError(f"individual Turtle did not parse: {exc}") from exc
    payload = graph.serialize(format="xml")
    raw = payload.encode("utf-8") if isinstance(payload, str) else payload
    data_onto = world.get_ontology("http://ollab.local/individuals")
    data_onto.load(fileobj=io.BytesIO(raw), only_local=True)


def _unsatisfiable_classes(world: World) -> tuple[str, ...]:
    from owlready2 import Nothing

    found: list[str] = []
    for cls in world.classes():
        iri = getattr(cls, "iri", None)
        if not isinstance(iri, str) or iri == _NOTHING:
            continue
        equivalents = list(getattr(cls, "equivalent_to", ()))
        if any(item == Nothing or getattr(item, "iri", None) == _NOTHING for item in equivalents):
            found.append(iri)
    return tuple(sorted(set(found)))


def _failed(exc: Exception) -> ConsistencyReport:
    message = f"{type(exc).__name__}: {exc}"
    if len(message) > _ERROR_LIMIT:
        message = message[:_ERROR_LIMIT] + " [truncated]"
    return ConsistencyReport(consistent=None, unsatisfiable_classes=(), error=message)
