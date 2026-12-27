"""Control Flow Graph (CFG) extraction module for Python source code.

Parses Python code via the standard library ``ast`` module and produces a
structured graph of basic blocks and control-flow edges suitable for visual
rendering (flowcharts) and downstream annotation (e.g. LLM node summaries).
"""

from __future__ import annotations

import ast
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
import textwrap
from typing import Any, Sequence

from models import (
    CFGNode,
    ControlFlowGraph,
    EdgeKind,
    NodeKind,
    ProgramControlFlow,
    SourceSpan,
)

# Optional AST node types added in newer Python versions (3.10+ / 3.11+).
_MATCH_TYPE: tuple[type, ...] = (ast.Match,) if hasattr(ast, "Match") else ()
_MATCH_AS_TYPE: tuple[type, ...] = (ast.MatchAs,) if hasattr(ast, "MatchAs") else ()
_TRY_TYPES: tuple[type, ...] = (
    (ast.Try, ast.TryStar) if hasattr(ast, "TryStar") else (ast.Try,)
)
_TRY_STAR_TYPE: tuple[type, ...] = (ast.TryStar,) if hasattr(ast, "TryStar") else ()


# ---------------------------------------------------------------------------
# Internal Builder Context
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _PendingExit:
    """An unresolved outgoing edge waiting to be linked to the next node."""

    node_id: str
    kind: EdgeKind = EdgeKind.FALLTHROUGH
    label: str | None = None


@dataclass
class _LoopContext:
    """Tracks jump targets for ``break`` and ``continue`` inside a loop."""

    header_id: str
    break_exits: list[_PendingExit] = field(default_factory=list)


@dataclass
class _TryContext:
    """Tracks active exception and finally targets inside a ``try`` block."""

    handler_ids: list[str] = field(default_factory=list)
    finally_id: str | None = None
    loop_depth: int = 0
    has_return: bool = False
    has_exception: bool = False
    has_break: bool = False
    has_continue: bool = False


# ---------------------------------------------------------------------------
# AST -> CFG Builder
# ---------------------------------------------------------------------------


class CFGBuilder:
    """Builds a ``ProgramControlFlow`` by walking a Python AST."""

    def __init__(self, source: str, source_path: Path | None = None) -> None:
        self._source = source
        self._source_lines = source.splitlines()
        self._source_path = source_path
        self._module_name = "<module>"
        self._node_counter = 0
        self._loop_stack: list[_LoopContext] = []
        self._try_stack: list[_TryContext] = []
        self._function_cfgs: dict[str, ControlFlowGraph] = {}

    def build(self, module_name: str = "<module>") -> ProgramControlFlow:
        """Parse the source code and build CFGs for the module and its functions."""
        self._module_name = module_name
        self._node_counter = 0
        self._loop_stack.clear()
        self._try_stack.clear()
        self._function_cfgs.clear()

        filename = str(self._source_path) if self._source_path is not None else module_name
        tree = ast.parse(self._source, filename=filename)

        module_cfg = self._build_scope(
            name=module_name,
            qualname=module_name,
            body=tree.body,
        )
        return ProgramControlFlow(
            source_path=self._source_path,
            module_cfg=module_cfg,
            functions=dict(self._function_cfgs),
        )

    # -- Scope construction -------------------------------------------------

    def _build_scope(
        self,
        name: str,
        qualname: str,
        body: Sequence[ast.stmt],
    ) -> ControlFlowGraph:
        """Create ENTRY/EXIT nodes and populate the CFG for a scope's body."""
        # Isolate loop and try stacks for nested scopes (functions/methods).
        saved_loops = self._loop_stack
        saved_tries = self._try_stack
        self._loop_stack = []
        self._try_stack = []

        try:
            entry_node = CFGNode(
                id=self._next_node_id("entry"),
                kind=NodeKind.ENTRY,
                label=f"ENTRY {qualname}",
            )
            exit_node = CFGNode(
                id=self._next_node_id("exit"),
                kind=NodeKind.EXIT,
                label=f"EXIT {qualname}",
            )
            cfg = ControlFlowGraph(
                name=name,
                qualname=qualname,
                entry_id=entry_node.id,
                exit_id=exit_node.id,
            )
            cfg.add_node(entry_node)
            cfg.add_node(exit_node)

            exits = self._build_statements(
                cfg,
                body,
                [_PendingExit(entry_node.id)],
            )
            self._connect(cfg, exits, exit_node.id)
            return self._post_process(cfg)
        finally:
            self._loop_stack = saved_loops
            self._try_stack = saved_tries

    def _build_statements(
        self,
        cfg: ControlFlowGraph,
        stmts: Sequence[ast.stmt],
        incoming: list[_PendingExit],
    ) -> list[_PendingExit]:
        """Process a sequence of statements, returning dangling exit edges.

        Consecutive simple (non-branching) statements are grouped into a
        single ``NodeKind.BLOCK`` node; compound or jump statements split the
        flow and delegate to their dedicated handlers.
        """
        current = list(incoming)
        pending_simple: list[ast.stmt] = []

        def flush_simple() -> None:
            nonlocal current, pending_simple
            if not pending_simple:
                return
            snippet, span = self._extract_snippet(pending_simple)
            block_node = CFGNode(
                id=self._next_node_id("block"),
                kind=NodeKind.BLOCK,
                statements=list(pending_simple),
                source_snippet=snippet,
                span=span,
                label=snippet,
            )
            cfg.add_node(block_node)
            self._connect(cfg, current, block_node.id)
            current = [_PendingExit(block_node.id)]
            pending_simple = []

        for stmt in stmts:
            if not current:
                # Statements after an unconditional jump are unreachable.
                break

            if self._is_compound_or_jump(stmt):
                flush_simple()
                current = self._dispatch_statement(cfg, stmt, current)
            else:
                pending_simple.append(stmt)

        flush_simple()
        return current

    def _is_compound_or_jump(self, stmt: ast.stmt) -> bool:
        """Return True if ``stmt`` splits or redirects control flow."""
        return isinstance(
            stmt,
            (
                ast.If,
                ast.For,
                ast.AsyncFor,
                ast.While,
                ast.With,
                ast.AsyncWith,
                ast.Return,
                ast.Raise,
                ast.Break,
                ast.Continue,
                ast.FunctionDef,
                ast.AsyncFunctionDef,
                ast.ClassDef,
                *_TRY_TYPES,
                *_MATCH_TYPE,
            ),
        )

    def _dispatch_statement(
        self,
        cfg: ControlFlowGraph,
        stmt: ast.stmt,
        incoming: list[_PendingExit],
    ) -> list[_PendingExit]:
        """Route a compound or jump statement to its dedicated handler."""
        if isinstance(stmt, ast.If):
            return self._handle_if(cfg, stmt, incoming)
        if isinstance(stmt, (ast.For, ast.AsyncFor)):
            return self._handle_for(cfg, stmt, incoming)
        if isinstance(stmt, ast.While):
            return self._handle_while(cfg, stmt, incoming)
        if isinstance(stmt, _TRY_TYPES):
            return self._handle_try(cfg, stmt, incoming)
        if isinstance(stmt, (ast.With, ast.AsyncWith)):
            return self._handle_with(cfg, stmt, incoming)
        if _MATCH_TYPE and isinstance(stmt, _MATCH_TYPE):
            return self._handle_match(cfg, stmt, incoming)
        if isinstance(stmt, ast.Return):
            return self._handle_return(cfg, stmt, incoming)
        if isinstance(stmt, ast.Raise):
            return self._handle_raise(cfg, stmt, incoming)
        if isinstance(stmt, ast.Break):
            return self._handle_break(cfg, stmt, incoming)
        if isinstance(stmt, ast.Continue):
            return self._handle_continue(cfg, stmt, incoming)
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return self._handle_function_def(cfg, stmt, incoming, cfg.qualname)
        if isinstance(stmt, ast.ClassDef):
            return self._handle_class_def(cfg, stmt, incoming, cfg.qualname)
        raise TypeError(f"Unsupported compound statement: {type(stmt).__name__}")

    # -- Statement handlers -------------------------------------------------

    def _handle_if(
        self,
        cfg: ControlFlowGraph,
        stmt: ast.If,
        incoming: list[_PendingExit],
    ) -> list[_PendingExit]:
        """Create a branch node with TRUE/FALSE edges for ``if``/``elif``/``else``."""
        test_src = self._expr_snippet(stmt.test)
        header = f"if {test_src}:"
        branch_node = CFGNode(
            id=self._next_node_id("if"),
            kind=NodeKind.BRANCH,
            statements=[stmt],
            source_snippet=header,
            span=self._span_to_expr(stmt, stmt.test),
            label=f"if {test_src}",
        )
        cfg.add_node(branch_node)
        self._connect(cfg, incoming, branch_node.id)

        then_exits = self._build_statements(
            cfg,
            stmt.body,
            [_PendingExit(branch_node.id, EdgeKind.TRUE, "True")],
        )

        false_edge = _PendingExit(branch_node.id, EdgeKind.FALSE, "False")
        if stmt.orelse:
            else_exits = self._build_statements(cfg, stmt.orelse, [false_edge])
        else:
            else_exits = [false_edge]

        return then_exits + else_exits

    def _handle_for(
        self,
        cfg: ControlFlowGraph,
        stmt: ast.For | ast.AsyncFor,
        incoming: list[_PendingExit],
    ) -> list[_PendingExit]:
        """Create a loop header, body, back-edge, and optional ``else`` branch."""
        prefix = "async for" if isinstance(stmt, ast.AsyncFor) else "for"
        target_src = self._expr_snippet(stmt.target)
        iter_src = self._expr_snippet(stmt.iter)
        header = f"{prefix} {target_src} in {iter_src}:"

        header_node = CFGNode(
            id=self._next_node_id("for"),
            kind=NodeKind.LOOP,
            statements=[stmt],
            source_snippet=header,
            span=self._span_to_expr(stmt, stmt.iter),
            label=f"{prefix} {target_src} in {iter_src}",
        )
        cfg.add_node(header_node)
        self._connect(cfg, incoming, header_node.id)

        loop_ctx = _LoopContext(header_id=header_node.id)
        self._loop_stack.append(loop_ctx)
        try:
            body_exits = self._build_statements(
                cfg,
                stmt.body,
                [_PendingExit(header_node.id, EdgeKind.LOOP_BODY, "next")],
            )
        finally:
            self._loop_stack.pop()

        self._connect_loop_back(cfg, body_exits, header_node.id)

        loop_exit = [_PendingExit(header_node.id, EdgeKind.LOOP_EXIT, "done")]
        if stmt.orelse:
            orelse_exits = self._build_statements(cfg, stmt.orelse, loop_exit)
        else:
            orelse_exits = loop_exit

        return orelse_exits + loop_ctx.break_exits

    def _handle_while(
        self,
        cfg: ControlFlowGraph,
        stmt: ast.While,
        incoming: list[_PendingExit],
    ) -> list[_PendingExit]:
        """Create a loop header, condition edges, back-edge, and optional ``else``."""
        test_src = self._expr_snippet(stmt.test)
        header = f"while {test_src}:"

        header_node = CFGNode(
            id=self._next_node_id("while"),
            kind=NodeKind.LOOP,
            statements=[stmt],
            source_snippet=header,
            span=self._span_to_expr(stmt, stmt.test),
            label=f"while {test_src}",
        )
        cfg.add_node(header_node)
        self._connect(cfg, incoming, header_node.id)

        loop_ctx = _LoopContext(header_id=header_node.id)
        self._loop_stack.append(loop_ctx)
        try:
            body_exits = self._build_statements(
                cfg,
                stmt.body,
                [_PendingExit(header_node.id, EdgeKind.LOOP_BODY, "True")],
            )
        finally:
            self._loop_stack.pop()

        self._connect_loop_back(cfg, body_exits, header_node.id)

        loop_exit = [_PendingExit(header_node.id, EdgeKind.LOOP_EXIT, "False")]
        if stmt.orelse:
            orelse_exits = self._build_statements(cfg, stmt.orelse, loop_exit)
        else:
            orelse_exits = loop_exit

        return orelse_exits + loop_ctx.break_exits

    def _handle_try(
        self,
        cfg: ControlFlowGraph,
        stmt: Any,
        incoming: list[_PendingExit],
    ) -> list[_PendingExit]:
        """Wire ``try``, ``except``, ``else``, and ``finally`` control flow."""
        try_node = CFGNode(
            id=self._next_node_id("try"),
            kind=NodeKind.TRY,
            statements=[stmt],
            source_snippet="try:",
            span=SourceSpan(
                start_line=stmt.lineno,
                end_line=stmt.lineno,
                start_col=stmt.col_offset,
                end_col=stmt.col_offset + len("try:"),
            ),
            label="try",
        )
        cfg.add_node(try_node)
        self._connect(cfg, incoming, try_node.id)

        except_kw = "except*" if (_TRY_STAR_TYPE and isinstance(stmt, _TRY_STAR_TYPE)) else "except"
        handler_pairs: list[tuple[ast.ExceptHandler, CFGNode, str]] = []
        for handler in stmt.handlers:
            exc_type = self._expr_snippet(handler.type) if handler.type is not None else ""
            exc_alias = f" as {handler.name}" if handler.name else ""
            header = f"{except_kw} {exc_type}{exc_alias}:" if exc_type else f"{except_kw}:"
            handler_node = CFGNode(
                id=self._next_node_id("except"),
                kind=NodeKind.EXCEPT,
                statements=[],
                source_snippet=header,
                span=self._node_span(handler),
                label=header.rstrip(":"),
            )
            cfg.add_node(handler_node)
            handler_pairs.append((handler, handler_node, exc_type or "Exception"))

        finally_node: CFGNode | None = None
        if stmt.finalbody:
            finally_line = self._find_keyword_line(stmt.finalbody[0].lineno, "finally")
            finally_node = CFGNode(
                id=self._next_node_id("finally"),
                kind=NodeKind.FINALLY,
                statements=[],
                source_snippet="finally:",
                span=SourceSpan(
                    start_line=finally_line,
                    end_line=finally_line,
                ),
                label="finally",
            )
            cfg.add_node(finally_node)

        try_ctx = _TryContext(
            handler_ids=[node.id for _, node, _ in handler_pairs],
            finally_id=finally_node.id if finally_node is not None else None,
            loop_depth=len(self._loop_stack),
        )

        # Build the try body with both except handlers and finally active.
        self._try_stack.append(try_ctx)
        try:
            try_exits = self._build_statements(
                cfg,
                stmt.body,
                [_PendingExit(try_node.id)],
            )
        finally:
            self._try_stack.pop()

        # Model potential exceptions raised during the try block.
        if handler_pairs:
            for _, handler_node, exc_label in handler_pairs:
                cfg.add_edge(
                    try_node.id,
                    handler_node.id,
                    kind=EdgeKind.EXCEPTION,
                    label=exc_label,
                )
        elif finally_node is not None:
            cfg.add_edge(
                try_node.id,
                finally_node.id,
                kind=EdgeKind.EXCEPTION,
                label="exception",
            )

        # While building orelse and except bodies, exceptions are no longer
        # caught by this try's handlers, but its finally block still applies.
        finally_only_ctx: _TryContext | None = None
        if finally_node is not None:
            finally_only_ctx = _TryContext(
                handler_ids=[],
                finally_id=finally_node.id,
                loop_depth=len(self._loop_stack),
            )
            self._try_stack.append(finally_only_ctx)

        try:
            if stmt.orelse:
                normal_exits = self._build_statements(cfg, stmt.orelse, try_exits)
            else:
                normal_exits = try_exits

            handler_exits: list[_PendingExit] = []
            for handler, handler_node, _ in handler_pairs:
                exits = self._build_statements(
                    cfg,
                    handler.body,
                    [_PendingExit(handler_node.id)],
                )
                handler_exits.extend(exits)
        finally:
            if finally_only_ctx is not None:
                self._try_stack.pop()

        combined_exits = normal_exits + handler_exits
        if finally_node is None:
            return combined_exits

        # Merge flags recorded while inside try, orelse, or except blocks.
        has_return = try_ctx.has_return or (
            finally_only_ctx is not None and finally_only_ctx.has_return
        )
        has_exception = try_ctx.has_exception or (
            finally_only_ctx is not None and finally_only_ctx.has_exception
        )
        has_break = try_ctx.has_break or (
            finally_only_ctx is not None and finally_only_ctx.has_break
        )
        has_continue = try_ctx.has_continue or (
            finally_only_ctx is not None and finally_only_ctx.has_continue
        )

        self._connect(cfg, combined_exits, finally_node.id)
        final_exits = self._build_statements(
            cfg,
            stmt.finalbody,
            [_PendingExit(finally_node.id)],
        )

        if has_return:
            self._route_return_exits(cfg, final_exits)
        if has_exception:
            self._route_exception_exits(cfg, final_exits)
        if has_break and self._loop_stack:
            for exit_ in final_exits:
                self._loop_stack[-1].break_exits.append(
                    _PendingExit(exit_.node_id, EdgeKind.BREAK, "break")
                )
        if has_continue and self._loop_stack:
            for exit_ in final_exits:
                cfg.add_edge(
                    exit_.node_id,
                    self._loop_stack[-1].header_id,
                    kind=EdgeKind.CONTINUE,
                    label="continue",
                )

        # Only continue normal fallthrough if at least one path reached finally normally.
        return final_exits if combined_exits else []

    def _handle_with(
        self,
        cfg: ControlFlowGraph,
        stmt: ast.With | ast.AsyncWith,
        incoming: list[_PendingExit],
    ) -> list[_PendingExit]:
        """Model context manager entry, body execution, and exit."""
        prefix = "async with" if isinstance(stmt, ast.AsyncWith) else "with"
        items: list[str] = []
        last_expr: ast.AST = stmt
        for item in stmt.items:
            ctx_src = self._expr_snippet(item.context_expr)
            if item.optional_vars is not None:
                var_src = self._expr_snippet(item.optional_vars)
                items.append(f"{ctx_src} as {var_src}")
                last_expr = item.optional_vars
            else:
                items.append(ctx_src)
                last_expr = item.context_expr
        header = f"{prefix} {', '.join(items)}:"

        with_node = CFGNode(
            id=self._next_node_id("with"),
            kind=NodeKind.BLOCK,
            statements=[stmt],
            source_snippet=header,
            span=self._span_to_expr(stmt, last_expr),
            label=header.rstrip(":"),
        )
        cfg.add_node(with_node)
        self._connect(cfg, incoming, with_node.id)

        return self._build_statements(
            cfg,
            stmt.body,
            [_PendingExit(with_node.id)],
        )

    def _handle_match(
        self,
        cfg: ControlFlowGraph,
        stmt: Any,
        incoming: list[_PendingExit],
    ) -> list[_PendingExit]:
        """Create a branch node with CASE edges for structural pattern matching."""
        subj_src = self._expr_snippet(stmt.subject)
        header = f"match {subj_src}:"
        match_node = CFGNode(
            id=self._next_node_id("match"),
            kind=NodeKind.BRANCH,
            statements=[stmt],
            source_snippet=header,
            span=self._span_to_expr(stmt, stmt.subject),
            label=f"match {subj_src}",
        )
        cfg.add_node(match_node)
        self._connect(cfg, incoming, match_node.id)

        all_exits: list[_PendingExit] = []
        has_irrefutable = False

        for case in stmt.cases:
            pat_src = self._expr_snippet(case.pattern)
            if case.guard is not None:
                guard_src = self._expr_snippet(case.guard)
                case_label = f"case {pat_src} if {guard_src}"
            else:
                case_label = f"case {pat_src}"

            if (
                _MATCH_AS_TYPE
                and isinstance(case.pattern, _MATCH_AS_TYPE)
                and case.pattern.pattern is None
                and case.guard is None
            ):
                has_irrefutable = True

            case_exits = self._build_statements(
                cfg,
                case.body,
                [_PendingExit(match_node.id, EdgeKind.CASE, case_label)],
            )
            all_exits.extend(case_exits)

        if not has_irrefutable:
            all_exits.append(_PendingExit(match_node.id, EdgeKind.FALSE, "no match"))

        return all_exits

    def _handle_return(
        self,
        cfg: ControlFlowGraph,
        stmt: ast.Return,
        incoming: list[_PendingExit],
    ) -> list[_PendingExit]:
        """Emit a RETURN node connected to the enclosing finally or scope EXIT."""
        snippet, span = self._extract_snippet([stmt])
        ret_node = CFGNode(
            id=self._next_node_id("return"),
            kind=NodeKind.RETURN,
            statements=[stmt],
            source_snippet=snippet,
            span=span,
            label=snippet,
        )
        cfg.add_node(ret_node)
        self._connect(cfg, incoming, ret_node.id)
        self._route_return_exits(cfg, [_PendingExit(ret_node.id, EdgeKind.RETURN, "return")])
        return []

    def _handle_raise(
        self,
        cfg: ControlFlowGraph,
        stmt: ast.Raise,
        incoming: list[_PendingExit],
    ) -> list[_PendingExit]:
        """Emit a RAISE node routed to the enclosing except/finally or EXIT."""
        snippet, span = self._extract_snippet([stmt])
        raise_node = CFGNode(
            id=self._next_node_id("raise"),
            kind=NodeKind.RAISE,
            statements=[stmt],
            source_snippet=snippet,
            span=span,
            label=snippet,
        )
        cfg.add_node(raise_node)
        self._connect(cfg, incoming, raise_node.id)
        self._route_exception_exits(
            cfg, [_PendingExit(raise_node.id, EdgeKind.EXCEPTION, "raise")]
        )
        return []

    def _handle_break(
        self,
        cfg: ControlFlowGraph,
        stmt: ast.Break,
        incoming: list[_PendingExit],
    ) -> list[_PendingExit]:
        """Record a break jump to be linked once the enclosing loop finishes."""
        snippet, span = self._extract_snippet([stmt])
        break_node = CFGNode(
            id=self._next_node_id("break"),
            kind=NodeKind.BLOCK,
            statements=[stmt],
            source_snippet=snippet,
            span=span,
            label="break",
        )
        cfg.add_node(break_node)
        self._connect(cfg, incoming, break_node.id)

        if self._loop_stack:
            try_ctx = self._innermost_finally_in_loop()
            if try_ctx is not None and try_ctx.finally_id is not None:
                try_ctx.has_break = True
                cfg.add_edge(
                    break_node.id,
                    try_ctx.finally_id,
                    kind=EdgeKind.BREAK,
                    label="break",
                )
            else:
                self._loop_stack[-1].break_exits.append(
                    _PendingExit(break_node.id, EdgeKind.BREAK, "break")
                )
        return []

    def _handle_continue(
        self,
        cfg: ControlFlowGraph,
        stmt: ast.Continue,
        incoming: list[_PendingExit],
    ) -> list[_PendingExit]:
        """Connect directly back to the innermost loop's header node."""
        snippet, span = self._extract_snippet([stmt])
        cont_node = CFGNode(
            id=self._next_node_id("continue"),
            kind=NodeKind.BLOCK,
            statements=[stmt],
            source_snippet=snippet,
            span=span,
            label="continue",
        )
        cfg.add_node(cont_node)
        self._connect(cfg, incoming, cont_node.id)

        if self._loop_stack:
            try_ctx = self._innermost_finally_in_loop()
            if try_ctx is not None and try_ctx.finally_id is not None:
                try_ctx.has_continue = True
                cfg.add_edge(
                    cont_node.id,
                    try_ctx.finally_id,
                    kind=EdgeKind.CONTINUE,
                    label="continue",
                )
            else:
                cfg.add_edge(
                    cont_node.id,
                    self._loop_stack[-1].header_id,
                    kind=EdgeKind.CONTINUE,
                    label="continue",
                )
        return []

    def _handle_function_def(
        self,
        cfg: ControlFlowGraph,
        stmt: ast.FunctionDef | ast.AsyncFunctionDef,
        incoming: list[_PendingExit],
        parent_qualname: str,
    ) -> list[_PendingExit]:
        """Build a separate CFG for the function body and record the def statement."""
        func_qualname = self._register_function_cfg(stmt, parent_qualname)
        header, span = self._extract_def_header(stmt)

        def_node = CFGNode(
            id=self._next_node_id("def"),
            kind=NodeKind.BLOCK,
            statements=[stmt],
            source_snippet=header,
            span=span,
            label=header.splitlines()[-1].rstrip(":"),
            metadata={"defines": func_qualname, "kind": "function"},
        )
        cfg.add_node(def_node)
        self._connect(cfg, incoming, def_node.id)
        return [_PendingExit(def_node.id)]

    def _handle_class_def(
        self,
        cfg: ControlFlowGraph,
        stmt: ast.ClassDef,
        incoming: list[_PendingExit],
        parent_qualname: str,
    ) -> list[_PendingExit]:
        """Extract CFGs for methods defined inside the class body."""
        class_qualname = self._child_qualname(parent_qualname, stmt.name)
        header, span = self._extract_def_header(stmt)

        class_node = CFGNode(
            id=self._next_node_id("class"),
            kind=NodeKind.BLOCK,
            statements=[stmt],
            source_snippet=header,
            span=span,
            label=header.splitlines()[-1].rstrip(":"),
            metadata={"defines": class_qualname, "kind": "class"},
        )
        cfg.add_node(class_node)
        self._connect(cfg, incoming, class_node.id)

        self._collect_class_members(stmt.body, class_qualname)
        return [_PendingExit(class_node.id)]

    # -- Helpers & post-processing ------------------------------------------

    def _child_qualname(self, parent_qualname: str, name: str) -> str:
        if parent_qualname == self._module_name:
            return name
        return f"{parent_qualname}.{name}"

    def _register_function_cfg(
        self,
        stmt: ast.FunctionDef | ast.AsyncFunctionDef,
        parent_qualname: str,
    ) -> str:
        base_qualname = self._child_qualname(parent_qualname, stmt.name)
        qualname = base_qualname
        if qualname in self._function_cfgs:
            qualname = f"{base_qualname}@{stmt.lineno}"
            suffix = 2
            while qualname in self._function_cfgs:
                qualname = f"{base_qualname}@{stmt.lineno}_{suffix}"
                suffix += 1

        func_cfg = self._build_scope(
            name=stmt.name,
            qualname=qualname,
            body=stmt.body,
        )
        self._function_cfgs[qualname] = func_cfg
        return qualname

    def _collect_class_members(
        self,
        body: Sequence[ast.stmt],
        class_qualname: str,
    ) -> None:
        """Recursively extract CFGs for methods and nested classes."""
        for stmt in body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._register_function_cfg(stmt, class_qualname)
            elif isinstance(stmt, ast.ClassDef):
                nested_qualname = self._child_qualname(class_qualname, stmt.name)
                self._collect_class_members(stmt.body, nested_qualname)
            elif isinstance(stmt, ast.If):
                self._collect_class_members(stmt.body, class_qualname)
                self._collect_class_members(stmt.orelse, class_qualname)
            elif isinstance(stmt, _TRY_TYPES):
                self._collect_class_members(stmt.body, class_qualname)
                for handler in stmt.handlers:
                    self._collect_class_members(handler.body, class_qualname)
                self._collect_class_members(stmt.orelse, class_qualname)
                self._collect_class_members(stmt.finalbody, class_qualname)
            elif isinstance(stmt, (ast.With, ast.AsyncWith)):
                self._collect_class_members(stmt.body, class_qualname)

    def _connect(
        self,
        cfg: ControlFlowGraph,
        incoming: Sequence[_PendingExit],
        target_id: str,
    ) -> None:
        for edge in incoming:
            cfg.add_edge(edge.node_id, target_id, kind=edge.kind, label=edge.label)

    def _connect_loop_back(
        self,
        cfg: ControlFlowGraph,
        body_exits: Sequence[_PendingExit],
        header_id: str,
    ) -> None:
        for edge in body_exits:
            if edge.kind == EdgeKind.FALLTHROUGH:
                cfg.add_edge(edge.node_id, header_id, kind=EdgeKind.LOOP_BACK, label=edge.label)
            else:
                cfg.add_edge(edge.node_id, header_id, kind=edge.kind, label=edge.label)

    def _innermost_finally_in_loop(self) -> _TryContext | None:
        current_depth = len(self._loop_stack)
        for try_ctx in reversed(self._try_stack):
            if try_ctx.loop_depth < current_depth:
                break
            if try_ctx.finally_id is not None:
                return try_ctx
        return None

    def _route_return_exits(
        self,
        cfg: ControlFlowGraph,
        exits: Sequence[_PendingExit],
    ) -> None:
        for try_ctx in reversed(self._try_stack):
            if try_ctx.finally_id is not None:
                try_ctx.has_return = True
                for exit_ in exits:
                    cfg.add_edge(
                        exit_.node_id,
                        try_ctx.finally_id,
                        kind=EdgeKind.RETURN,
                        label="return",
                    )
                return

        for exit_ in exits:
            cfg.add_edge(exit_.node_id, cfg.exit_id, kind=EdgeKind.RETURN, label="return")

    def _route_exception_exits(
        self,
        cfg: ControlFlowGraph,
        exits: Sequence[_PendingExit],
    ) -> None:
        for try_ctx in reversed(self._try_stack):
            if try_ctx.handler_ids:
                for exit_ in exits:
                    for handler_id in try_ctx.handler_ids:
                        cfg.add_edge(
                            exit_.node_id,
                            handler_id,
                            kind=EdgeKind.EXCEPTION,
                            label="raise",
                        )
                return
            if try_ctx.finally_id is not None:
                try_ctx.has_exception = True
                for exit_ in exits:
                    cfg.add_edge(
                        exit_.node_id,
                        try_ctx.finally_id,
                        kind=EdgeKind.EXCEPTION,
                        label="raise",
                    )
                return

        for exit_ in exits:
            cfg.add_edge(exit_.node_id, cfg.exit_id, kind=EdgeKind.EXCEPTION, label="raise")

    def _next_node_id(self, prefix: str = "n") -> str:
        """Generate a unique node identifier within the current build."""
        self._node_counter += 1
        return f"{prefix}_{self._node_counter}"

    def _extract_snippet(self, stmts: Sequence[ast.stmt]) -> tuple[str, SourceSpan | None]:
        """Slice the original source text and compute the combined ``SourceSpan``."""
        if not stmts:
            return "", None

        start_line = min(s.lineno for s in stmts)
        end_line = max((s.end_lineno or s.lineno) for s in stmts)
        start_col = stmts[0].col_offset
        end_col = stmts[-1].end_col_offset or 0

        raw = "\n".join(self._source_lines[start_line - 1 : end_line])
        snippet = textwrap.dedent(raw).strip("\n")
        span = SourceSpan(
            start_line=start_line,
            end_line=end_line,
            start_col=start_col,
            end_col=end_col,
        )
        return snippet, span

    def _extract_def_header(
        self,
        stmt: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef,
    ) -> tuple[str, SourceSpan]:
        """Extract the declaration header (including decorators) without the body."""
        start_line = stmt.lineno
        if stmt.decorator_list:
            start_line = min(start_line, *(d.lineno for d in stmt.decorator_list))

        first_body = stmt.body[0] if stmt.body else None
        if first_body is not None and first_body.lineno == stmt.lineno:
            # Single-line definition such as `def f(): pass`.
            line = self._source_lines[stmt.lineno - 1]
            header = line[stmt.col_offset : first_body.col_offset].strip()
            end_line = stmt.lineno
        elif first_body is not None and first_body.lineno > start_line:
            end_line = first_body.lineno - 1
            while end_line > start_line and not self._source_lines[end_line - 1].strip():
                end_line -= 1
            raw = "\n".join(self._source_lines[start_line - 1 : end_line])
            header = textwrap.dedent(raw).strip("\n")
        else:
            end_line = stmt.lineno
            header = self._source_lines[stmt.lineno - 1].strip()

        span = SourceSpan(
            start_line=start_line,
            end_line=end_line,
            start_col=stmt.col_offset,
            end_col=len(self._source_lines[end_line - 1]) if end_line <= len(self._source_lines) else 0,
        )
        return header, span

    def _expr_snippet(self, node: ast.AST) -> str:
        """Return the source text for an expression/pattern AST node."""
        segment = ast.get_source_segment(self._source, node)
        if segment is not None:
            return segment.strip()
        return ast.unparse(node)

    def _node_span(self, node: ast.AST) -> SourceSpan | None:
        lineno = getattr(node, "lineno", None)
        if lineno is None:
            return None
        return SourceSpan(
            start_line=lineno,
            end_line=getattr(node, "end_lineno", None) or lineno,
            start_col=getattr(node, "col_offset", 0),
            end_col=getattr(node, "end_col_offset", 0) or 0,
        )

    def _find_keyword_line(self, before_line: int, keyword: str) -> int:
        """Locate the nearest preceding line starting with ``keyword``."""
        for lineno in range(before_line - 1, 0, -1):
            if self._source_lines[lineno - 1].lstrip().startswith(keyword):
                return lineno
        return before_line

    def _span_to_expr(self, stmt: ast.stmt, expr: ast.AST) -> SourceSpan:
        end_line = getattr(expr, "end_lineno", None) or stmt.lineno
        end_col = getattr(expr, "end_col_offset", None) or 0
        return SourceSpan(
            start_line=stmt.lineno,
            end_line=end_line,
            start_col=stmt.col_offset,
            end_col=end_col,
        )

    def _post_process(self, cfg: ControlFlowGraph) -> ControlFlowGraph:
        """Prune unreachable nodes (always preserving ENTRY and EXIT)."""
        adj: dict[str, list[str]] = {}
        for edge in cfg.edges:
            adj.setdefault(edge.source_id, []).append(edge.target_id)

        reachable: set[str] = {cfg.entry_id, cfg.exit_id}
        queue: deque[str] = deque([cfg.entry_id])
        while queue:
            nid = queue.popleft()
            for target_id in adj.get(nid, ()):
                if target_id not in reachable:
                    reachable.add(target_id)
                    queue.append(target_id)

        cfg.nodes = {nid: node for nid, node in cfg.nodes.items() if nid in reachable}
        cfg.edges = [
            edge
            for edge in cfg.edges
            if edge.source_id in reachable and edge.target_id in reachable
        ]
        return cfg


# ---------------------------------------------------------------------------
# Public Convenience API
# ---------------------------------------------------------------------------


def extract_control_flow(
    source: str,
    *,
    module_name: str = "<module>",
) -> ProgramControlFlow:
    """Extract the control flow graphs from a Python source code string."""
    return CFGBuilder(source).build(module_name=module_name)


def extract_control_flow_from_file(path: str | Path) -> ProgramControlFlow:
    """Read a Python file from disk and extract its control flow graphs."""
    file_path = Path(path)
    source = file_path.read_text(encoding="utf-8")
    return CFGBuilder(source, source_path=file_path).build(module_name=file_path.stem)
