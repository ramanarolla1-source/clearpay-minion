# OpenMinion 0.1.26 Building-Block Findings & DX Feedback

1. **OpenAI-Compatible Endpoints & Tool-Call Serialization (`tools=[]`):**
   - When connecting OpenMinion `0.1.26` via the `openai` provider adapter to OpenAI-compatible endpoints (such as Google Gemini's `/v1beta/openai/`), attaching `@tool` schemas on synthesis turns can cause the model to emit raw JSON `tool_calls` blocks inside plain text instead of structured tool invocations.
   - **Workaround & Recommendation:** Separating deterministic `READ_ONLY` `@tool` data collection from a `tools=[]` synthesis turn avoids raw JSON leakage. Adding a native `google` / `gemini` provider adapter or automatic fallback parser for fenced JSON tool blocks would improve cross-provider resilience.
2. **Config Schema Coupling (`agents` + `providers`):**
   - `openminion doctor` validates `providers.openai` (`OPENAI_API_KEY`) while `Agent` runtime bootstrap enforces non-empty `agents` catalog entries (`ConfigValidationError: OpenMinionConfig.agents is empty`). Unifying `openminion config init` to scaffold both blocks consistently prevents first-run config drift.
3. **Windows ACL Diagnostics (`openminion doctor`):**
   - On Windows (`win32`), `openminion doctor` skips POSIX mode-bit permission checks across `.openminion/agents.json`, `state`, and `memory`. Adding native Windows `icacls` / user-SID ownership checks would give Windows builders parity with POSIX security posture validation.
4. **Future Annotations & `@tool` Introspection:**
   - Avoiding `from __future__ import annotations` in modules registering `@tool` functions prevents runtime type-hint resolution failures during tool schema generation.
