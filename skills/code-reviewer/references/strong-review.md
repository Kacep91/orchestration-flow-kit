# Strong Review

Strong review is one session-bounded, mutually exclusive group over the same
complete `.tasks/<slug>/reviewer.task.md`. It uses the native Sol High lane and
the external lanes selected by `check_review_usage.py`:

- `opencode-go`: DeepSeek and GLM;
- `deepseek`: direct DeepSeek only, with a degraded result;
- `none`: no external dispatch and incomplete evidence.

Every lane returns exactly one `ofk.review-lane-result.v1` JSON object. The
canonical [schema](review-lane-result.v1.schema.json) and
[validator](../scripts/validate_review_lane_result.py) define the report
contract; this reference does not duplicate its fields. The model never emits
the validator-produced `ofk.review-acceptance.v1` group result.

Run the quota check once before dispatch, set the session-used flag before the
first lane, and do not retry or switch providers mid-flight. Every selected
external lane receives the same packet, `--thinking max`, no tools, and no OMP.

```bash
python3 skills/pi-worker/scripts/check_review_usage.py

# For the opencode-go route, run both external lanes.
python3 skills/pi-worker/scripts/run_pi_worker.py \
  --model opencode-go/deepseek-v4-pro \
  --thinking max \
  --task-file .tasks/<slug>/reviewer.task.md \
  --cwd . \
  --out .tasks/<slug>/deepseek-review.report.json \
  --timeout 1200

python3 skills/pi-worker/scripts/run_pi_worker.py \
  --model opencode-go/glm-5.2 \
  --thinking max \
  --task-file .tasks/<slug>/reviewer.task.md \
  --cwd . \
  --out .tasks/<slug>/glm-review.report.json \
  --timeout 1200
```

```bash
# For the direct fallback route, run only DeepSeek and mark the group degraded.
python3 skills/pi-worker/scripts/run_pi_worker.py \
  --model deepseek/deepseek-v4-pro \
  --thinking max \
  --task-file .tasks/<slug>/reviewer.task.md \
  --cwd . \
  --out .tasks/<slug>/deepseek-review.report.json \
  --timeout 1200
```

Validate each report with report mode, then validate the complete lane set with
group mode. A missing, failed, transport-invalid, schema-invalid, or
semantically inconsistent selected lane is incomplete evidence, not a passing
review. The group validator computes completeness, degradation, finding
references, and the precedence verdict. Do not infer a verdict from process
exit status or replace a failed report with another model.

After correctness and contract checks, each lane makes one compact
replacement-first complexity pass. This remains part of the selected review,
not a separate mode or a `ponytail-review` companion. Do not schedule an
automatic follow-up after remediation.
