# Policy capacity growth during constraint attachment

This additive experiment keeps the historical v0.1.1 reproduction and artifacts intact. `candidate.patch` changes only the quota policy: the owner may preserve or increase active policy capacity, while a delegate must preserve it exactly. It does not permit active decreases, change the dispatcher or cap adapter, or migrate existing Pockets. The candidate requires a new adapter commitment and a fresh deployment. It is experimental and unaudited.

## Observations

The historical experiment funds active policies with 600 CKB. With a 61 CKB payment already committed, the original inline Quota policy occupies 517 CKB; adding the cap inline occupies 582 CKB. The shared-definition form grows from 494 to 496 CKB. An inline policy funded with 517 CKB can attach the cap while switching to the shared form, whose successor occupies 496 CKB. At the exact minima, equal-capacity attachment passes script dry runs but `send_transaction` rejects the undersized successor. Owner-funded growth to either minimum meets occupied capacity but returns dispatcher error 46, consistent with the original quota policy's equal-capacity check. Error 46 does not independently identify the rejecting inner validator.

The candidate commits both 517→582 inline and 494→496 shared attachment while preserving identity and expenditure. Delegate capacity increases and decreases, owner decreases, owner top-up with protected fund input, and attachment with a quota-state change were rejected. A 62 CKB payment was valid before attachment and rejected afterward with sufficient quota; 61 CKB committed. Owner closure and late-deposit recovery committed.

This is an application-level lifecycle design option relevant to [Metatype issue #3](https://github.com/a19q3/ckb-metatype/issues/3), not a dispatcher vulnerability.

## Reproduce

Use a Unix-like environment with Git, Rust 1.95.0 and `riscv64imac-unknown-none-elf`, Python 3 with `venv`, curl, GitHub CLI, and CKB 0.210.0 supporting IntegrationTest and Experiment RPC. The scripts use disposable loopback-only devnets. Public CKB RPC is used only by the existing baseline helper for read-only retrieval. Set `CKB` to your executable and run from the repository root:

```sh
export CKB=/absolute/path/to/ckb
export WORK="$(mktemp -d)"
export ROOT="$PWD"
git clone . "$WORK/candidate"
git -C "$WORK/candidate" checkout --detach bddc0e5176a65ebc5f91d8019936d236d0b924a1
git -C "$WORK/candidate" apply "$ROOT/research/capacity-growth/candidate.patch"
git clone https://github.com/a19q3/ckb-metatype.git "$WORK/metatype"
git -C "$WORK/metatype" checkout --detach 8376ae4a5d47e10969e7a3a7c6ef3afe81471e0e
mkdir -p "$WORK/historical" "$WORK/boundary" "$WORK/candidate-results"
(cd "$WORK/candidate" && bash tools/build-contracts.sh > "$WORK/candidate-contracts.json")
gh release download v0.1.1 --repo a19q3/quotacell-metatype-experiment --dir "$WORK/historical" \
  --pattern contracts-v0.1.1.json --pattern composed-fund-lock --pattern quota-adapter --pattern quotacell-payment-cap
gh release download v0.1.0 --repo a19q3/ckb-metatype --pattern metatype --dir "$WORK/historical"
python3 -m venv "$WORK/venv"
"$WORK/venv/bin/pip" install -r "$WORK/metatype/tools/requirements.txt"
"$WORK/venv/bin/python" tools/baseline.py "$WORK/baseline"
export EXPERIMENT="$WORK/candidate" METATYPE_TOOLS="$WORK/metatype/tools"
export HISTORICAL_ARTIFACTS="$WORK/historical" BASELINE="$WORK/baseline"
export CANDIDATE_MANIFEST="$WORK/candidate-contracts.json"
export CANDIDATE_BINARIES="$WORK/candidate/target/riscv64imac-unknown-none-elf/release"
OUT="$WORK/boundary" "$WORK/venv/bin/python" research/capacity-growth/boundary.py
OUT="$WORK/candidate-results" "$WORK/venv/bin/python" research/capacity-growth/qualify.py
"$WORK/venv/bin/python" research/capacity-growth/regression.py --check
"$WORK/venv/bin/python" research/capacity-growth/regression.py > "$WORK/candidate-regression.json"
```

`boundary.py` verifies the historical binaries against the v0.1.1 manifest; `qualify.py` verifies candidate binaries against the freshly generated manifest and the unchanged cap/dispatcher against their historical hashes. `regression.py` runs the original `tools/compare.py` without modifying it or historical files. It changes only the expected quota-adapter hash in a temporary copy of the historical identity manifest, and verifies the candidate manifest. Because build paths can affect ELF bytes, use the candidate manifest from the same build; do not replace the published manifest or bypass the original runner's historical hash check. The `original_quota_sha256` field in candidate regression output denotes the candidate hash in this isolated replay.

## Evidence and regression

Raw signed transactions, node RPC responses and snapshots are in [boundary.json](evidence/boundary.json) and [candidate.json](evidence/candidate.json). The independently signed ordering test is in [transaction-ordering.json](evidence/transaction-ordering.json). [regression.json](evidence/regression.json) records the full original workload including fixed, successor-state and group-message payment-reference modes; [regression-comparison.json](evidence/regression-comparison.json) compares it to the independent baseline. [candidate-contracts.json](evidence/candidate-contracts.json) records the tested build, not a replacement historical manifest.

| Profile | Committed | Positive dry runs | Expected rejections |
| --- | ---: | ---: | ---: |
| A | 10 | 1 | 11 |
| B | 14 | 1 | 11 |
| C | 14 | 2 | 12 |
| D | 14 | 2 | 14 |
| E | 15 | 4 | 16 |

Case outcomes, rejection signatures, transaction/witness sizes, dependency counts and policy occupied capacities matched the independent baseline. The affected profiles' custom code-cell capacity increased by a net 16 CKB: the rebuilt lock cell decreased 8 CKB and the modified quota code cell increased 24 CKB. Eighty measured cycle values differed by −35,537 to +49,990; fresh signatures and changed/rebuilt code can both affect cycles. The baseline and candidate used CKB 0.210.0 build `2592ddf`, while the published evidence records build `119598b`. Cargo registry paths were embedded in locally rebuilt ELFs, so their hashes are build-path-sensitive. These observations do not isolate a single cause for cycle differences.
