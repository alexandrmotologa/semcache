# Cache Poisoning Defense and Prompt Prefix Alignment Math

## 1. Hard-Slot Semantic Guard Formula

Let a request carry tuple $r = (t_r, v_r, q_r, e_r, d_r, a_r)$ where:
- $t_r$: `tenant_id`
- $v_r$: active `kb_version`
- $q_r$: normalized query vector in $\mathbb{R}^{384}$ with $\|q_r\|_2 = 1$
- $e_r$: sorted unique set of numeric/entity identifiers (order IDs, invoice IDs, SKUs, monetary values, percentages)
- $d_r$: sorted unique set of temporal tokens (years, quarters, ISO dates, month-year markers)
- $a_r$: canonical action/polarity signature (for example, `cancel:pos`, `enable:pos`, `enable:neg`, `refund:pos`)

For a candidate cache entry $c = (t_c, v_c, q_c, e_c, d_c, a_c, \tau_c)$ with expiry $\tau_c$:

- **Naive semantic hit condition** (intentionally unsafe baseline):
  $$\cos(q_r, q_c) = q_r \cdot q_c \ge \theta$$

- **Guarded semantic hit condition**:
  $$(\tau_c > \text{now}) \land (t_r = t_c) \land (v_r = v_c) \land (e_r = e_c) \land (d_r = d_c) \land (a_r = a_c) \land (\cos(q_r, q_c) \ge \theta)$$

Any candidate passing $\cos(q_r, q_c) \ge \theta$ in Naive mode that violates one or more hard-slot predicates or TTL validity is recorded as a **poison hit**, along with the exact mismatch list (`tenant_mismatch`, `kb_version_mismatch`, `entity_mismatch`, `temporal_mismatch`, `action_mismatch`, `ttl_expired`).

## 2. Cosine Threshold Sweep Metrics

Given a labeled workload partitioned into eligible queries $P$ (exact matches and safe paraphrases), adversarial trap queries $A$ (same topic, conflicting entity/year/action/tenant/version), and non-cacheable queries $N$ (PII or mutating operations):

- **True Hit Rate** $= \frac{|\text{exact\_hits}| + |\text{semantic\_true\_hits}|}{|P|} \times 100$
- **Poison Rate** $= \frac{|\text{poison\_hits}|}{|A|} \times 100$
- **Projected 100K Spend** weights each query outcome by the selected model preset:
  - L1 or L2 hit: zero upstream LLM input/output tokens, only local lookup overhead.
  - L2/L1 miss (with L4 prefix cache): `cached_prefix_tokens * P_cached + (total_input - cached_prefix_tokens) * P_input + output_tokens * P_output`.
  - L3 embedding hit removes the modeled embedding latency and embedding API cost when configured.

## 3. Prompt Prefix Cache Alignment

For an ordered list of prompt blocks $B = [b_1, b_2, \dots, b_n]$ where each block has token count $w_i$ and volatility $\sigma_i \in \{\text{static}, \text{dynamic}\}$:

Let $k$ be the first index where $\sigma_k = \text{dynamic}$ (or $n + 1$ if all blocks are static).
- Raw cacheable prefix tokens: $W_{\text{raw}} = \sum_{i=1}^{k-1} w_i$
- Optimal reordered prefix tokens: $W_{\text{opt}} = \sum_{i : \sigma_i = \text{static}} w_i$
- Given provider minimum prefix threshold $M$ (for example `1,024` tokens):
  $$W_{\text{eff}}(W) = \begin{cases} W & \text{if } W \ge M \\ 0 & \text{otherwise} \end{cases}$$

Input cost delta per month for $R$ requests:
$$\Delta C = R \cdot \frac{W_{\text{eff}}(W_{\text{opt}}) - W_{\text{eff}}(W_{\text{raw}})}{10^6} \cdot (P_{\text{uncached}} - P_{\text{cached}})$$

## 4. Latency Waterfall Provenance

Each lookup returns stage durations separated into two explicit provenance types:
- `measured`: real elapsed wall-clock time inside the FastAPI process (`exact_lookup_ms`, `embed_ms`, `vector_lookup_ms`, `guard_check_ms`).
- `modeled`: parameterized provider preset durations (`rewrite_ms`, `rerank_ms`, `ttft_ms`, `tpot_decode_ms`) representing realistic upstream LLM time-to-first-token and decode latency on misses.
