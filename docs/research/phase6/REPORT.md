# Phase 6 retrieval experiments

Measured December 9, 2026. This is a 30-question development evaluation, not a general accuracy claim.

See [methods, installation and exact commands](METHODS.md),
[environment metadata](environment.json), and the
[claim-level review example](claim-support-example.json).

## Comparison

| Method | R@1 | R@3 | R@5 | R@10 | P@5 | MRR@10 | Multi-file complete@10 | Warm median ms | Warm P95 ms | Model load s | Index/cache s | Newly encoded | Raw vector bytes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Lexical baseline | 0.2963 | 0.4444 | 0.5062 | 0.5062 | 0.1259 | 0.4056 | 0.5000 | 3.62 | 22.70 | 0.000 | 0.000 | 0 | 0 |
| Semantic | 0.3765 | 0.5988 | 0.6852 | 0.6852 | 0.1963 | 0.5722 | 0.2500 | 31.50 | 65.51 | 2.389 | 94.582 | 221 | 339456 |
| Hybrid | 0.2963 | 0.5988 | 0.6543 | 0.6914 | 0.1642 | 0.5231 | 0.5000 | 30.36 | 61.36 | 1.209 | 0.280 | 0 | 339456 |
| Hybrid + symbols (development) | 0.4691 | 0.6728 | 0.6914 | 0.7284 | 0.1753 | 0.7022 | 0.5000 | 42.75 | 107.03 | 1.532 | 0.499 | 0 | 339456 |

## Interpretation and recommendation

Semantic retrieval improves ItsDangerous Recall@5 from 0.519 to 1.000, but loses
part of the multi-file recruiter workflow J09 (1.000 lexical versus 0.500
semantic). Hybrid recovers J09, yet loses the ItsDangerous purpose evidence I01
at K=5 (semantic 1.000 versus hybrid 0.000). Rank fusion is not a guarantee of
better relevance. For I08 it also loses part of the timed-serializer evidence.

I03/base64_decode, I04/_CompactJSON and I06/Signer.unsign are useful semantic
successes over the lexical baseline. R01/R02/R03/R06/R07/R08/R09 remain failures
under strict full-span Recall@5 across the original three methods. The opt-in
symbol experiment recovers the named URL validator R05 and improves first-hit
ranking, but does not resolve broad architecture or persistence questions.

I01's semantic first results include GitHub issue templates before README purpose
evidence. J09 ranks recruiter CSS before the relevant route and implementation.
The RepoGuard lexical baseline has no positive gold-range overlap in its returned
context; broad documentation, generic terms and long chunks are material problems.
The exact returned ranges above/below are the evidence for these observations.

Recommend optional hybrid for broader evidence coverage while retaining lexical
as the cheap fallback. Keep exact-symbol boosting experimental: the development
arm has the best measured MRR, but higher latency and exposure to this benchmark.
Do not switch all applications to semantic-only on this evidence. Evaluate
token-aware, declaration-bounded chunks and a separately held-out repository set
before promoting the symbol boost or tuning fusion weights. Do not blanket-remove
documentation, CSS, tests or fixtures: relevance depends on the question.

## Per-repository results

| Snapshot | Method | R@1 | R@3 | R@5 | R@10 | P@5 | MRR@10 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| I | Lexical baseline | 0.0556 | 0.3333 | 0.5185 | 0.5185 | 0.1556 | 0.2722 |
| I | Semantic | 0.5741 | 0.8519 | 1.0000 | 1.0000 | 0.2778 | 0.8426 |
| I | Hybrid | 0.0556 | 0.8519 | 0.8519 | 0.8519 | 0.2333 | 0.4028 |
| I | Hybrid + symbols (development) | 0.4630 | 0.8519 | 0.8519 | 0.9630 | 0.2222 | 0.7731 |
| R | Lexical baseline | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| R | Semantic | 0.1111 | 0.1111 | 0.1111 | 0.1111 | 0.1111 | 0.2037 |
| R | Hybrid | 0.0000 | 0.0000 | 0.1111 | 0.2222 | 0.0370 | 0.1667 |
| R | Hybrid + symbols (development) | 0.1111 | 0.2222 | 0.2222 | 0.2222 | 0.0815 | 0.3333 |
| J | Lexical baseline | 0.8333 | 1.0000 | 1.0000 | 1.0000 | 0.2222 | 0.9444 |
| J | Semantic | 0.4444 | 0.8333 | 0.9444 | 0.9444 | 0.2000 | 0.6704 |
| J | Hybrid | 0.8333 | 0.9444 | 1.0000 | 1.0000 | 0.2222 | 1.0000 |
| J | Hybrid + symbols (development) | 0.8333 | 0.9444 | 1.0000 | 1.0000 | 0.2222 | 1.0000 |

I = ItsDangerous; R = historical RepoGuard; J = job-portal frontend. Each has nine answerable and one unanswerable question.

## Per-question Recall@5

| Question | Lexical | Semantic | Hybrid | Hybrid + symbols |
| --- | ---: | ---: | ---: | ---: |
| I01 | 0.0000 | 1.0000 | 0.0000 | 0.0000 |
| I02 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| I03 | 0.0000 | 1.0000 | 1.0000 | 1.0000 |
| I04 | 0.0000 | 1.0000 | 1.0000 | 1.0000 |
| I05 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| I06 | 0.0000 | 1.0000 | 1.0000 | 1.0000 |
| I07 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| I08 | 0.6667 | 1.0000 | 0.6667 | 0.6667 |
| I09 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| I10 | N/A (unanswerable) | N/A (unanswerable) | N/A (unanswerable) | N/A (unanswerable) |
| R01 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| R02 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| R03 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| R04 | 0.0000 | 1.0000 | 1.0000 | 1.0000 |
| R05 | 0.0000 | 0.0000 | 0.0000 | 1.0000 |
| R06 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| R07 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| R08 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| R09 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| R10 | N/A (unanswerable) | N/A (unanswerable) | N/A (unanswerable) | N/A (unanswerable) |
| J01 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| J02 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| J03 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| J04 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| J05 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| J06 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| J07 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| J08 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| J09 | 1.0000 | 0.5000 | 1.0000 | 1.0000 |
| J10 | N/A (unanswerable) | N/A (unanswerable) | N/A (unanswerable) | N/A (unanswerable) |

Every raw result JSON contains all top-K returned ranges, per-question metrics and five warm latency samples. No vectors or model weights are included in these research JSON files.

## Unanswerable retrieval diagnostics

| Question | Method | Returned at K=5 |
| --- | --- | ---: |
| I10 | Lexical baseline | 5 |
| I10 | Semantic | 5 |
| I10 | Hybrid | 5 |
| I10 | Hybrid + symbols (development) | 5 |
| R10 | Lexical baseline | 2 |
| R10 | Semantic | 5 |
| R10 | Hybrid | 3 |
| R10 | Hybrid + symbols (development) | 3 |
| J10 | Lexical baseline | 5 |
| J10 | Semantic | 5 |
| J10 | Hybrid | 5 |
| J10 | Hybrid + symbols (development) | 5 |

These are retrieval diagnostics only. Returning a source chunk does not make an unanswerable question answerable. Abstention and answer correctness were not tested through new generation requests.

## Representative cases

### I03

Lexical baseline: `tests/test_itsdangerous/test_signer.py:1-80`, `tests/test_itsdangerous/test_encoding.py:1-37`, `src/itsdangerous/timed.py:81-160`, `src/itsdangerous/exc.py:1-80`, `tests/test_itsdangerous/test_timed.py:1-79`.
Semantic: `src/itsdangerous/encoding.py:1-54`, `src/itsdangerous/url_safe.py:1-80`, `tests/test_itsdangerous/test_encoding.py:1-37`, `src/itsdangerous/__init__.py:1-17`, `src/itsdangerous/signer.py:241-266`.
Hybrid: `tests/test_itsdangerous/test_encoding.py:1-37`, `tests/test_itsdangerous/test_signer.py:1-80`, `src/itsdangerous/encoding.py:1-54`, `src/itsdangerous/url_safe.py:1-80`, `src/itsdangerous/timed.py:81-160`.
Hybrid + symbols (development): `src/itsdangerous/encoding.py:1-54`, `tests/test_itsdangerous/test_encoding.py:1-37`, `tests/test_itsdangerous/test_signer.py:1-80`, `src/itsdangerous/url_safe.py:1-80`, `src/itsdangerous/timed.py:81-160`.

### I04

Lexical baseline: `src/itsdangerous/signer.py:81-160`, `src/itsdangerous/serializer.py:1-80`, `src/itsdangerous/url_safe.py:1-80`, `src/itsdangerous/signer.py:1-80`, `src/itsdangerous/signer.py:161-170`.
Semantic: `src/itsdangerous/_json.py:1-18`, `src/itsdangerous/serializer.py:81-160`, `src/itsdangerous/url_safe.py:1-80`, `src/itsdangerous/serializer.py:1-80`, `src/itsdangerous/serializer.py:321-394`.
Hybrid: `src/itsdangerous/serializer.py:1-80`, `src/itsdangerous/url_safe.py:1-80`, `src/itsdangerous/signer.py:81-160`, `src/itsdangerous/_json.py:1-18`, `src/itsdangerous/serializer.py:81-138`.
Hybrid + symbols (development): `src/itsdangerous/_json.py:1-18`, `src/itsdangerous/serializer.py:1-80`, `src/itsdangerous/url_safe.py:1-80`, `src/itsdangerous/signer.py:81-160`, `src/itsdangerous/serializer.py:81-138`.

### I06

Lexical baseline: `tests/test_itsdangerous/test_signer.py:1-80`, `tests/test_itsdangerous/test_timed.py:1-79`, `tests/test_itsdangerous/test_signer.py:81-109`, `src/itsdangerous/timed.py:1-80`, `src/itsdangerous/timed.py:161-228`.
Semantic: `src/itsdangerous/signer.py:241-266`, `src/itsdangerous/timed.py:161-228`, `tests/test_itsdangerous/test_signer.py:1-80`, `tests/test_itsdangerous/test_signer.py:81-109`, `tests/test_itsdangerous/test_timed.py:81-115`.
Hybrid: `tests/test_itsdangerous/test_signer.py:1-80`, `src/itsdangerous/timed.py:161-228`, `tests/test_itsdangerous/test_signer.py:81-109`, `src/itsdangerous/signer.py:241-266`, `tests/test_itsdangerous/test_timed.py:1-79`.
Hybrid + symbols (development): `src/itsdangerous/signer.py:241-266`, `tests/test_itsdangerous/test_signer.py:1-80`, `src/itsdangerous/timed.py:1-80`, `src/itsdangerous/timed.py:161-228`, `src/itsdangerous/signer.py:81-160`.

### I01

Lexical baseline: `tests/test_itsdangerous/test_url_safe.py:1-24`, `tests/test_itsdangerous/test_timed.py:1-79`, `tests/test_itsdangerous/test_signer.py:1-80`, `tests/test_itsdangerous/test_serializer.py:1-80`, `tests/test_itsdangerous/test_encoding.py:1-37`.
Semantic: `.github/ISSUE_TEMPLATE/feature-request.md:1-15`, `.github/ISSUE_TEMPLATE/bug-report.md:1-27`, `pyproject.toml:1-80`, `README.md:1-50`, `docs/conf.py:1-55`.
Hybrid: `tests/test_itsdangerous/test_url_safe.py:1-24`, `.github/ISSUE_TEMPLATE/feature-request.md:1-15`, `tests/test_itsdangerous/test_timed.py:1-79`, `.github/ISSUE_TEMPLATE/bug-report.md:1-27`, `tests/test_itsdangerous/test_signer.py:1-80`.
Hybrid + symbols (development): `tests/test_itsdangerous/test_url_safe.py:1-24`, `.github/ISSUE_TEMPLATE/feature-request.md:1-15`, `tests/test_itsdangerous/test_timed.py:1-79`, `.github/ISSUE_TEMPLATE/bug-report.md:1-27`, `tests/test_itsdangerous/test_signer.py:1-80`.

### I08

Lexical baseline: `README.md:1-50`, `tests/test_itsdangerous/test_timed.py:81-115`, `pyproject.toml:81-160`, `tests/test_itsdangerous/test_timed.py:1-79`, `src/itsdangerous/timed.py:161-228`.
Semantic: `src/itsdangerous/timed.py:161-228`, `tests/test_itsdangerous/test_timed.py:81-115`, `tests/test_itsdangerous/test_timed.py:1-79`, `src/itsdangerous/exc.py:1-80`, `src/itsdangerous/timed.py:81-160`.
Hybrid: `tests/test_itsdangerous/test_timed.py:81-115`, `src/itsdangerous/timed.py:161-228`, `tests/test_itsdangerous/test_timed.py:1-79`, `README.md:1-50`, `pyproject.toml:81-160`.
Hybrid + symbols (development): `src/itsdangerous/timed.py:161-228`, `tests/test_itsdangerous/test_timed.py:81-115`, `tests/test_itsdangerous/test_timed.py:1-79`, `README.md:1-50`, `pyproject.toml:81-160`.

### J09

Lexical baseline: `src/App.jsx:1-32`, `src/pages/RecruiterDashboard.jsx:1-80`, `src/pages/AdminDashboard.jsx:1-80`, `src/pages/RecruiterDashboard.module.css:1-80`, `src/pages/SignupPage.jsx:1-66`.
Semantic: `src/pages/RecruiterDashboard.module.css:1-80`, `src/App.jsx:1-32`, `src/pages/AdminDashboard.jsx:1-80`, `src/pages/RecruiterDashboard.module.css:241-267`, `src/pages/RecruiterDashboard.jsx:81-125`.
Hybrid: `src/App.jsx:1-32`, `src/pages/RecruiterDashboard.module.css:1-80`, `src/pages/AdminDashboard.jsx:1-80`, `src/pages/RecruiterDashboard.jsx:1-80`, `src/pages/RecruiterDashboard.module.css:241-267`.
Hybrid + symbols (development): `src/App.jsx:1-32`, `src/pages/RecruiterDashboard.module.css:1-80`, `src/pages/AdminDashboard.jsx:1-80`, `src/pages/RecruiterDashboard.jsx:1-80`, `src/pages/RecruiterDashboard.module.css:241-267`.

### R01

Lexical baseline: `README.md:161-213`, `PROJECT_STATUS.md:81-103`.
Semantic: `docs/INTERVIEW_GUIDE.md:1-72`, `docs/RAG_PIPELINE.md:1-20`.
Hybrid: `docs/RAG_PIPELINE.md:1-40`, `SECURITY.md:1-25`.
Hybrid + symbols (development): `backend/tests/test_repository_profile.py:1-51`, `docs/RAG_PIPELINE.md:1-40`, `SECURITY.md:1-7`.

### R05

Lexical baseline: `backend/tests/test_analyzer.py:1-80`, `docs/INTERVIEW_GUIDE.md:1-72`, `backend/tests/test_github_transport.py:241-270`.
Semantic: `backend/tests/test_github_transport.py:241-320`, `SECURITY.md:1-44`, `backend/app/services/analyzer.py:81-87`.
Hybrid: `backend/tests/test_github_transport.py:241-320`, `backend/tests/test_analyzer.py:1-80`, `SECURITY.md:1-33`.
Hybrid + symbols (development): `backend/app/services/analyzer.py:81-160`, `backend/tests/test_github_transport.py:241-320`, `backend/tests/test_analyzer.py:1-80`, `backend/app/services/analyzer.py:1-80`, `SECURITY.md:1-8`.

