# Phase 7: claim grounding and question-held-out retrieval

This is a same-agent-authored, same-repository question holdout. It is not independent human validation or repository-held-out testing. The 45 questions were frozen before ranking; no ranking parameters were tuned afterward.

## Retrieval comparison

| Method | R@1 | R@3 | R@5 | R@10 | P@5 | MRR@10 | Multi-file complete@10 | Median ms | P95 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Lexical | 0.3205 | 0.5641 | 0.6282 | 0.6282 | 0.1560 | 0.5128 | 0.5000 | 5.31 | 38.84 |
| Semantic | 0.3462 | 0.5897 | 0.6410 | 0.6795 | 0.1564 | 0.5316 | 0.5000 | 47.09 | 89.03 |
| Hybrid | 0.3205 | 0.6282 | 0.6410 | 0.6795 | 0.1701 | 0.5863 | 0.5000 | 50.60 | 99.38 |
| Hybrid + symbols | 0.4487 | 0.6923 | 0.6795 | 0.7051 | 0.1803 | 0.6047 | 0.5000 | 48.44 | 119.35 |

Metrics use 39 answerable questions. Six unanswerable questions are excluded from recall/precision/MRR and recorded separately. Four multi-file questions yield 2/4 complete evidence coverage for every method.

## Returned chunks under the 12,000-character budget

| Method | Requested K | Min | Median | Max |
| --- | ---: | ---: | ---: | ---: |
| Lexical | 1 | 1 | 1 | 1 |
| Lexical | 3 | 2 | 3 | 3 |
| Lexical | 5 | 2 | 5 | 5 |
| Lexical | 10 | 2 | 5 | 8 |
| Semantic | 1 | 1 | 1 | 1 |
| Semantic | 3 | 2 | 3 | 3 |
| Semantic | 5 | 2 | 5 | 5 |
| Semantic | 10 | 2 | 6 | 9 |
| Hybrid | 1 | 1 | 1 | 1 |
| Hybrid | 3 | 2 | 3 | 3 |
| Hybrid | 5 | 2 | 5 | 5 |
| Hybrid | 10 | 2 | 5 | 9 |
| Hybrid + symbols | 1 | 1 | 1 | 1 |
| Hybrid + symbols | 3 | 2 | 3 | 3 |
| Hybrid + symbols | 5 | 2 | 5 | 5 |
| Hybrid + symbols | 10 | 2 | 5 | 9 |

## Per-repository metrics

| Repository | Method | R@1 | R@3 | R@5 | R@10 | P@5 | MRR@10 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| I | Lexical | 0.5385 | 0.9231 | 0.9615 | 0.9615 | 0.2077 | 0.7244 |
| I | Semantic | 0.3846 | 0.6923 | 0.7308 | 0.7308 | 0.1615 | 0.5154 |
| I | Hybrid | 0.5385 | 0.8462 | 0.9615 | 0.8077 | 0.2038 | 0.6372 |
| I | Hybrid + symbols | 0.8462 | 0.9615 | 0.9615 | 0.8846 | 0.2000 | 0.6923 |
| R | Lexical | 0.0000 | 0.0385 | 0.0385 | 0.0385 | 0.0256 | 0.0385 |
| R | Semantic | 0.2308 | 0.4231 | 0.4231 | 0.4231 | 0.1077 | 0.3462 |
| R | Hybrid | 0.0000 | 0.2692 | 0.1923 | 0.3462 | 0.1026 | 0.3077 |
| R | Hybrid + symbols | 0.0769 | 0.3462 | 0.3077 | 0.3462 | 0.1372 | 0.3077 |
| J | Lexical | 0.4231 | 0.7308 | 0.8846 | 0.8846 | 0.2346 | 0.7756 |
| J | Semantic | 0.4231 | 0.6538 | 0.7692 | 0.8846 | 0.2000 | 0.7333 |
| J | Hybrid | 0.4231 | 0.7692 | 0.7692 | 0.8846 | 0.2038 | 0.8141 |
| J | Hybrid + symbols | 0.4231 | 0.7692 | 0.7692 | 0.8846 | 0.2038 | 0.8141 |

I = ItsDangerous; R = historical RepoGuard; J = job-portal frontend. Each repository has 13 answerable and two unanswerable questions.

## Per-question Recall@5

| ID | Lexical | Semantic | Hybrid | Hybrid + symbols |
| --- | ---: | ---: | ---: | ---: |
| HI01 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| HI02 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| HI03 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| HI04 | 1.0000 | 0.0000 | 1.0000 | 1.0000 |
| HI05 | 1.0000 | 0.0000 | 1.0000 | 1.0000 |
| HI06 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| HI07 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| HI08 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| HI09 | 0.5000 | 0.5000 | 0.5000 | 0.5000 |
| HI10 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| HI11 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| HI12 | 1.0000 | 0.0000 | 1.0000 | 1.0000 |
| HI13 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| HI14 | N/A | N/A | N/A | N/A |
| HI15 | N/A | N/A | N/A | N/A |
| HR01 | 0.0000 | 1.0000 | 1.0000 | 1.0000 |
| HR02 | 0.0000 | 1.0000 | 0.0000 | 0.5000 |
| HR03 | 0.0000 | 1.0000 | 0.0000 | 0.0000 |
| HR04 | 0.5000 | 0.5000 | 0.5000 | 0.5000 |
| HR05 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| HR06 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| HR07 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| HR08 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| HR09 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| HR10 | 0.0000 | 0.0000 | 0.0000 | 1.0000 |
| HR11 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| HR12 | 0.0000 | 1.0000 | 1.0000 | 1.0000 |
| HR13 | 0.0000 | 1.0000 | 0.0000 | 0.0000 |
| HR14 | N/A | N/A | N/A | N/A |
| HR15 | N/A | N/A | N/A | N/A |
| HJ01 | 1.0000 | 0.5000 | 0.5000 | 0.5000 |
| HJ02 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| HJ03 | 1.0000 | 0.0000 | 0.0000 | 0.0000 |
| HJ04 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| HJ05 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| HJ06 | 0.5000 | 0.5000 | 0.5000 | 0.5000 |
| HJ07 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| HJ08 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| HJ09 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| HJ10 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| HJ11 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| HJ12 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| HJ13 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| HJ14 | N/A | N/A | N/A | N/A |
| HJ15 | N/A | N/A | N/A | N/A |

All K-specific returned paths/ranges, counts and latency samples are in the machine-readable result files. All experiment branches recorded zero provider fallbacks; there were no external provider requests.

## Representative outcomes

- HI04, HI05 and HI12: lexical recovers complete gold ranges where semantic misses them; hybrid recovers the lexical evidence.
- HR01 and HR12: semantic recovers the pinned-TLS design and migration fields that lexical misses; hybrid also recovers them.
- HR03 and HR13: semantic succeeds but fusion loses evidence under the context budget.
- HR10: experimental symbol boosting recovers file_tree evidence that the other methods miss.
- HJ01: lexical covers both bootstrap files; vector-based arms return only part of the required multi-file evidence.
- HJ03: lexical finds the placeholder Login link; semantic and hybrid miss it.
- HR05, HR06, HR07, HR08, HR09, HR11 and HJ10 have zero full-range Recall@5 across all four arms.

### Returned contexts for failure inspection

**HR03**

Lexical: `SECURITY.md:1-44`, `README.md:161-188`.
Semantic: `backend/app/services/github_transport.py:81-160`, `backend/tests/test_analyzer.py:161-167`, `docs/INTERVIEW_GUIDE.md:81-102`, `backend/app/services/github_transport.py:1-80`, `backend/app/services/github_transport.py:161-211`.
Hybrid: `docs/INTERVIEW_GUIDE.md:81-102`, `SECURITY.md:1-44`, `backend/app/services/github_transport.py:81-116`.
Hybrid + symbols: `docs/INTERVIEW_GUIDE.md:81-102`, `SECURITY.md:1-44`, `backend/app/services/github_transport.py:81-116`.

**HR05**

Lexical: `README.md:161-213`, `SECURITY.md:1-25`.
Semantic: `SECURITY.md:1-44`, `backend/tests/test_github_transport.py:241-320`, `frontend/src/App.tsx:241-254`.
Hybrid: `SECURITY.md:1-44`, `docs/INTERVIEW_GUIDE.md:81-102`, `README.md:161-172`.
Hybrid + symbols: `SECURITY.md:1-44`, `docs/INTERVIEW_GUIDE.md:81-102`, `README.md:161-172`.

**HR10**

Lexical: `SECURITY.md:1-44`, `docs/RAG_PIPELINE.md:1-20`.
Semantic: `backend/app/services/analyzer.py:561-640`, `backend/app/database.py:161-194`, `backend/app/services/analyzer.py:641-705`, `backend/app/main.py:241-320`, `backend/app/services/repository_profile.py:81-92`.
Hybrid: `SECURITY.md:1-44`, `backend/app/services/analyzer.py:561-640`, `docs/RAG_PIPELINE.md:1-6`.
Hybrid + symbols: `backend/app/main.py:161-240`, `backend/app/services/analyzer.py:561-640`, `SECURITY.md:1-33`.

**HR13**

Lexical: `PROJECT_STATUS.md:1-54`, `PROJECT_STATUS.md:81-103`.
Semantic: `.github/workflows/ci.yml:1-29`, `CONTRIBUTING.md:1-10`, `docs/INTERVIEW_GUIDE.md:81-102`, `README.md:241-260`, `README.md:161-200`.
Hybrid: `README.md:161-213`, `PROJECT_STATUS.md:1-24`.
Hybrid + symbols: `README.md:161-213`, `PROJECT_STATUS.md:1-24`.

**HJ01**

Lexical: `src/main.jsx:1-10`, `src/pages/SignupPage.jsx:1-80`, `src/pages/LoginPage.jsx:1-79`, `index.html:1-13`, `src/pages/SignupPage.jsx:81-131`.
Semantic: `src/main.jsx:1-10`, `package-lock.json:1-80`, `src/App.jsx:1-32`, `package.json:1-28`, `src/pages/LoginPage.jsx:1-79`.
Hybrid: `src/main.jsx:1-10`, `src/pages/LoginPage.jsx:1-79`, `src/pages/SignupPage.jsx:1-80`, `package-lock.json:1-80`, `src/App.jsx:1-32`.
Hybrid + symbols: `src/main.jsx:1-10`, `src/pages/LoginPage.jsx:1-79`, `src/pages/SignupPage.jsx:1-80`, `package-lock.json:1-80`, `src/App.jsx:1-32`.

**HJ03**

Lexical: `src/pages/LoginPage.jsx:1-79`, `src/pages/LoginPage.module.css:81-160`, `src/pages/SignupPage.jsx:1-80`, `src/pages/SignupPage.jsx:81-131`, `src/pages/LoginPage.module.css:1-79`.
Semantic: `src/App.jsx:1-32`, `src/pages/LoginPage.jsx:81-81`, `src/pages/SignupPage.jsx:1-80`, `src/pages/LoginPage.jsx:1-79`, `src/pages/LoginPage.module.css:1-79`.
Hybrid: `src/pages/LoginPage.jsx:1-79`, `src/pages/SignupPage.jsx:1-80`, `src/pages/LoginPage.module.css:1-79`, `src/App.jsx:1-32`, `src/pages/LoginPage.module.css:81-160`.
Hybrid + symbols: `src/pages/LoginPage.jsx:1-79`, `src/pages/SignupPage.jsx:1-80`, `src/pages/LoginPage.module.css:1-79`, `src/App.jsx:1-32`, `src/pages/LoginPage.module.css:81-160`.

**HJ10**

Lexical: `src/pages/RecruiterDashboard.jsx:1-80`, `src/pages/CandidateDashboard.jsx:1-80`, `src/pages/CandidateDashboard.jsx:81-133`, `src/App.jsx:1-32`, `src/pages/SignupPage.jsx:81-122`.
Semantic: `src/pages/RecruiterDashboard.jsx:1-80`, `src/pages/CandidateDashboard.jsx:1-80`, `src/pages/SignupPage.jsx:1-80`, `src/pages/RecruiterDashboard.module.css:161-240`, `src/pages/AdminDashboard.jsx:1-0`.
Hybrid: `src/pages/RecruiterDashboard.jsx:1-80`, `src/pages/CandidateDashboard.jsx:1-80`, `src/pages/CandidateDashboard.jsx:81-133`, `src/pages/SignupPage.jsx:1-63`.
Hybrid + symbols: `src/pages/RecruiterDashboard.jsx:1-80`, `src/pages/CandidateDashboard.jsx:1-80`, `src/pages/CandidateDashboard.jsx:81-133`, `src/pages/SignupPage.jsx:1-63`.

## Comparison with Phase 6

| Method | Phase 6 R@5 | Phase 7 R@5 | Phase 6 MRR@10 | Phase 7 MRR@10 |
| --- | ---: | ---: | ---: | ---: |
| Lexical | 0.5062 | 0.6282 | 0.4056 | 0.5128 |
| Semantic | 0.6852 | 0.6410 | 0.5722 | 0.5316 |
| Hybrid | 0.6543 | 0.6410 | 0.5231 | 0.5863 |
| Hybrid + symbols | 0.6914 | 0.6795 | 0.7022 | 0.6047 |

These are different questions, not a before/after accuracy improvement experiment. The corpus, model and ranking configurations are retained; case composition changes the averages. Symbol boosting remains experimental despite the strongest aggregate Phase 7 MRR.

## Recommendation

Retain the existing production selection: lexical without compatible vectors and optional hybrid with them. Hybrid improves overall MRR here but does not dominate lexical per repository. Keep symbol boosting opt-in; do not promote it on same-agent, same-repository evidence. Obtain new repositories and independent relevance review before selecting a new default or tuning rank fusion.

See [METHODS.md](METHODS.md) for exact matching rules, reproducible commands, claim rubric, indexing findings and limitations.
