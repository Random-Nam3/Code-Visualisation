"""Data model classes for representing Control Flow Graphs (CFGs)."""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any


class NodeKind(Enum):
    """Semantic role of a node in the control flow graph."""

    ENTRY = "entry"
    EXIT = "exit"
    BLOCK = "block"          # Straight-line sequence of statements
    BRANCH = "branch"        # Conditional test (if / elif / match)
    LOOP = "loop"            # Loop header (for / while)
    TRY = "try"              # Entry to a try block
    EXCEPT = "except"        # Exception handler header
    FINALLY = "finally"      # Finally cleanup block
    RETURN = "return"        # Explicit return statement
    RAISE = "raise"          # Explicit raise statement


class EdgeKind(Enum):
    """Type of control-flow transition between two nodes."""

    FALLTHROUGH = "fallthrough"  # Unconditional sequential flow
    TRUE = "true"                # Branch condition evaluated truthy
    FALSE = "false"              # Branch condition evaluated falsy
    CASE = "case"                # Match/case arm
    LOOP_BODY = "loop_body"      # Entering loop body
    LOOP_BACK = "loop_back"      # Back-edge returning to loop header
    LOOP_EXIT = "loop_exit"      # Normal loop termination
    BREAK = "break"              # Exiting loop via break
    CONTINUE = "continue"        # Jumping to loop header via continue
    EXCEPTION = "exception"      # Exceptional flow to an except/finally handler
    RETURN = "return"            # Flow to scope exit via return


@dataclass(frozen=True)
class SourceSpan:
    """Line and column range in the original source file (1-indexed lines)."""

    start_line: int
    end_line: int
    start_col: int = 0
    end_col: int = 0


@dataclass
class CFGNode:
    """A single node in a Control Flow Graph.

    Holds both the underlying AST statements and the raw source snippet so
    different views (code flowchart, LLM summary view, etc.) can render the
    same graph structure.
    """

    id: str
    kind: NodeKind
    statements: list[ast.stmt] = field(default_factory=list)
    source_snippet: str = ""
    span: SourceSpan | None = None
    label: str | None = None
    # Extensible storage for downstream views (e.g. LLM summaries, UI layout)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the node to a JSON-friendly dictionary."""
        raise NotImplementedError


@dataclass(frozen=True)
class CFGEdge:
    """A directed control-flow transition from one node to another."""

    source_id: str
    target_id: str
    kind: EdgeKind = EdgeKind.FALLTHROUGH
    label: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize the edge to a JSON-friendly dictionary."""
        raise NotImplementedError


@dataclass
class ControlFlowGraph:
    """Control flow graph for a single executable scope (module or function)."""

    name: str
    qualname: str
    entry_id: str
    exit_id: str
    nodes: dict[str, CFGNode] = field(default_factory=dict)
    edges: list[CFGEdge] = field(default_factory=list)

    def add_node(self, node: CFGNode) -> CFGNode:
        """Register a node in this graph."""
        raise NotImplementedError

    def add_edge(
        self,
        source_id: str,
        target_id: str,
        kind: EdgeKind = EdgeKind.FALLTHROUGH,
        label: str | None = None,
    ) -> CFGEdge:
        """Add a directed edge between two existing nodes."""
        raise NotImplementedError

    def successors(self, node_id: str) -> list[CFGEdge]:
        """Return all outgoing edges from ``node_id``."""
        raise NotImplementedError

    def predecessors(self, node_id: str) -> list[CFGEdge]:
        """Return all incoming edges to ``node_id``."""
        raise NotImplementedError

    def to_dict(self) -> dict[str, Any]:
        """Serialize the entire CFG to a JSON-friendly dictionary."""
        raise NotImplementedError


@dataclass
class ProgramControlFlow:
    """Collection of CFGs representing an entire Python module/program.

    Contains the top-level module CFG as well as individual CFGs for every
    function and method defined within the module.
    """

    source_path: Path | None
    module_cfg: ControlFlowGraph
    functions: dict[str, ControlFlowGraph] = field(default_factory=dict)

    def all_graphs(self) -> list[ControlFlowGraph]:
        """Return the module CFG followed by all function/method CFGs."""
        raise NotImplementedError

    def to_dict(self) -> dict[str, Any]:
        """Serialize the program's control flow graphs to a dictionary."""
        raise NotImplementedError
