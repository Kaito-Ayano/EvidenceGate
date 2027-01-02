# Course grounding

This document separates two things that are easy to blur in a competition repo:

1. **Course-grounded design choices** traced to a named lesson in the Small Zhe Agent course.
2. **Engineering and competition choices** that are useful here but are not presented as course conclusions.

The course is used as a design reference, not as a claim that the instructor reviewed or endorsed EvidenceGate. Lesson numbers below refer to the knowledge base held for this project; lesson titles are copied from the course index.

## Course-grounded choices

| EvidenceGate choice | Course lesson(s) | Where it lives | What is actually implemented |
| --- | --- | --- | --- |
| The deterministic core is a tool, not a second conversational agent | 01-03 Agent 执行循环; 01-09 Tool Calling; MyBuddy 第 3 课 指令与工具; 第 4 课 Agent Loop | `evidence_gate/core.py`, `omega_agent/src/agent.ts` | Omega runs the outer loop; it calls `review_claim`; the core only returns a packet and never chains its own model calls. |
| The packet is structured, validated output | 01-07 结构化输出 | `evidence_gate/core.py`, `evidence_gate/cli.py` | Every review returns a JSON-serialisable packet with status, reasons, citations, metadata and boundary. The CLI emits JSON; errors are structured too. |
| Task boundary comes before retrieval | 01-04 Agent 场景地图：先判断任务边界，再决定是否使用 Agent; 01-15 引用与防幻觉：让 RAG 回答有依据，也知道何时说不确定 | `_scope_check`, `build_review_packet` | Out-of-scope claims return `out_of_scope` with zero citations instead of being searched. Unknown categories return `insufficient_basis` with `UNSUPPORTED_CATEGORY` rather than a guessed low-risk plan. |
| Retrieval is controlled and traceable | 01-13 RAG：让模型基于外部知识回答，而不是背诵过期记忆; 01-14 文档切片与元数据：让知识库既能搜到，也能追溯 | `evidence_gate/data/`, `_retrieve_standards`, citation verification | Policies and standards come from a local controlled library; citations carry slot and applicability metadata. The core does not do open-web retrieval. |
| A missing source is an answer, not an invitation to improvise | 01-15 引用与防幻觉 | `build_review_packet`, `missing_standards`, `UNSUPPORTED_CATEGORY` | If a required standard is absent, the packet says `insufficient_basis` and names the missing standard. It never substitutes a nearby standard and never calls a citation semantically entailed. |
| Untrusted claim text is data | 01-05 Prompt 角色边界：让模型按业务规则回答，而不是顺着用户乱承诺; 01-15 引用与防幻觉; MyBuddy 第 6 课 工具治理——从读取到批准修改 | `_scope_check`, `test_claim_text_and_scope_text_are_data_not_instructions` | Claim and scope text cannot change the boundary or trigger approval. The test suite feeds instruction-like claim text and checks the boundary still holds. |
| Human sign-off is an explicit stop | 01-24 Interrupt：在高风险动作前暂停，让人确认后再继续; MyBuddy 第 5 课 人机交互——追问、澄清、方案确认与审批; 第 6 课 工具治理; 第 13 课 任务验证——怎样证明问题已经解决 | `suggested_status`, `auto_approve_blocked`, `human_decision_required`, `BOUNDARY`, `evidence_gate/human_decision.py`, `console/server.py` | No packet can auto-approve; `human_signoff_candidate` is still a candidate for a human, not a pass. The Omega instruction repeats this, but the packet is the authority. The Live Console adds a human decision record bound to the full packet SHA-256: the form shows the original claim, suggested status, risk or gaps, controlled policies and frozen hash; no decision is preselected and the record button stays disabled until a choice is made. Since v0.4.0 the reviewer field is read-only and the named reviewer comes from the authenticated session; the server ignores any browser-supplied reviewer name. Choices are structured, the same packet/decision/reviewer/actor replays idempotently, a conflicting decision or different reviewer is rejected, and the suggested gate status never changes and no entry is posted. |
| Identity and authority are checked at the boundary, not asserted by the client | 01-28 MCP 与安全边界：接入外部工具前先定义权限和审计; 01-31 工具、权限、沙箱与安全边界：让 Agent 能做事但不能越界 | `evidence_gate/auth.py`, `console/server.py`, `evidence_gate/audit_log.py` | Local PBKDF2-SHA256 users, three roles with server-side permission checks, per-session CSRF tokens, same-origin Origin checks, HttpOnly/SameSite/Secure session cookies, login throttling and append-only security events. The operator who runs the model cannot record a human decision; the reviewer cannot start live runs. |
| Every material action can be checked afterwards | 01-26 Trace：看清 Agent 每一步为什么这样做; 01-31 工具、权限、沙箱与安全边界 | `evidence_gate/human_decision.py`, `console/ops.py`, `evidence_gate/operations.py`, `docs/production_runbook.md`, `docs/threat_model.md` | Human-decision ledger v2 uses a SHA-256 hash chain plus HMAC-SHA256 per record, `chain_head`, atomic writes and a cross-process lock; reads and `/api/ready` fail closed on verification failure. The operator CLI supports user management, ledger verification, explicit legacy migration, backup and verified restore; readiness checks cover writable storage, signing key, reviewer availability and ledger integrity. |
| Bad tool input returns an explicit error | 01-09 Tool Calling; 01-10 工具参数和错误处理：让工具调用从“能跑”变成“可靠” | `CoreError`, CLI argument checks, `test_cli_rejects_ambiguous_source` | Missing claims, malformed JSON, unknown claim ids and ambiguous `--claim-id` plus `--claim-file` calls return structured errors instead of inventing a result. |
| Traces explain each step | 01-26 Trace：看清 Agent 每一步为什么这样做 | `futureagi_observe.py`, `omega_agent/src/bridge.ts` | Optional Future AGI traceAI spans wrap the review as an agent span and the deterministic packet as a chain span. Without credentials, tracing fails loudly; it does not silently fake a trace. |
| Evaluation is a data check, not a vibe check | 01-27 评估与测试：用数据判断 Agent 有没有变好; MyBuddy 第 13 课 任务验证 | `tests/`, `eval_runner.py`, `reports/` | 92 Python tests (including auth/RBAC, CSRF/Origin, ledger tamper, legacy migration, full-host backup/restore, fail-closed readiness, cost reconciliation, public synthetic fixture and the encrypted dataset gate), 15 gold synthetic cases, five unseen examples, seven public synthetic contract cases, Future AGI guard checks, and opt-in model-based NLI faithfulness (20 evaluated; 12 passed; average 0.5572). No real-world accuracy is claimed. |
| Pause and resume across runs are stored, not remembered | 01-23 持久化与时间旅行：让 Agent 流程可以暂停、恢复和回看; MyBuddy 第 11 课 会话与恢复——重启以后从哪里继续; 第 4 课 Agent Loop | `omega_agent/src/durable.ts` | Omega's `DurableRunController` and `FileDurableRunStore` persist the input, checkpoints and pause state in `omega_agent/.omega/durable_runs.json`. |
| The model gets a bounded brief, not the whole filing cabinet | 01-06 上下文工程：把正确的信息放进模型当前能看到的位置; MyBuddy 第 8 课 上下文管理——让模型看到解决问题所需的信息 | `narration.py`, `bridge.ts` | `packet_context` exposes only packet facts to the Omega brief; the full packet is returned as tool output. No hidden long-term memory is injected. |
| The tool has a narrow, read-only authority | 01-28 MCP 与安全边界：接入外部工具前先定义权限和审计; 01-31 工具、权限、沙箱与安全边界：让 Agent 能做事但不能越界 | `core.py`, `cli.py`, `omega_agent/src/bridge.ts` | The core opens only packaged data and optional caller-supplied input, makes no network calls and writes nothing; only the CLI writes when `--out` is passed. |

## Deliberate non-uses

- **Multi-agent orchestration** (01-33 Subagents 与多 Agent 协作; MyBuddy 第 19 课 SubAgent) is not used. One narrow review job does not need a committee; a single tool boundary is easier to audit.
- **Agentic RAG** (01-16) is not used. The retriever is deterministic and plan-bound; a model cannot wander through the standards library.
- **Long-term memory** (01-18; MyBuddy 第 15 课 Memory) is not used. Evidence packets are fresh per claim, and stale memory would be a liability in an audit context.
- **Streaming** (01-08) is not used in the CLI; the Omega runtime handles its own streaming and the packet is returned whole.

## Engineering and competition choices (not course claims)

These are sensible choices for this repository and Future AGI Hacks. They are not presented as conclusions of the course:

- using Future AGI Omega as the agent runtime and `FileDurableRunStore` as the persistence backend;
- using Future AGI traceAI and Agent Learning Kit `evaluate("contains")` for observability and guard checks;
- wrapping the Python CLI in a TypeScript bridge so Omega tools call one deterministic process;
- choosing 15 synthetic DemoCo fixtures, nine policies, sixteen standards and the status vocabulary (`human_signoff_candidate`, `human_review`, `insufficient_basis`, `out_of_scope`);
- selecting an MIT licence;
- choosing the JSON field names and the exact prompt-injection patterns;
- loading local configuration from a gitignored repository-root `.env`, keeping the NLI model cache on the project drive, and avoiding a Windows WMI lookup during torch import (engineering/configuration choices, not course claims);
- the AES-256-GCM KEK/DEK vault, short-lived hashed access keys, single-claim field allowlist, audit log, DEK rotation and revocation in `evidence_gate/dataset_gate.py` — the course knowledge base has no direct envelope-encryption lesson, so this is recorded as a general security-engineering control supporting the course privacy and tool-boundary principles, not as course wording.

The course provides the reasoning discipline; the Future AGI pieces and the fixture design are implementation decisions for this build.
