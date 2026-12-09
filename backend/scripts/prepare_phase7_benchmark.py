"""Serialize source-reviewed new questions, without executing retrieval rankings."""

import hashlib
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main():
    folder = ROOT / "docs/research/phase7"
    target = folder / "heldout-benchmark.json"
    if target.exists():
        raise SystemExit("Refusing to rewrite frozen judgments.")
    original = json.loads((ROOT / "docs/retrieval-benchmark.json").read_text())
    with sqlite3.connect((ROOT / "backend/.test-tmp/grounding-20261209/evaluation.db").as_uri() + "?mode=ro", uri=True) as db:
        records = {ident:json.loads(payload) for ident,payload in db.execute("SELECT id,payload FROM snapshots")}
    cases = []
    def add(alias, category, question, fact, spans=(), answerable=True):
        a = records[original["snapshots"][alias]["analysis_id"]]
        evidence = []
        for path, start, end in spans:
            lines = {}
            for c in a["chunks"]:
                if c["path"] == path:
                    lines.update(enumerate(c["text"].splitlines(), c["start_line"]))
            text = "\n".join(lines[i] for i in range(start, end + 1))
            evidence.append(dict(path=path,start_line=start,end_line=end,
                                 sha256=hashlib.sha256(text.encode()).hexdigest()))
        cases.append(dict(id=f"H{alias}{sum(c['snapshot']==alias for c in cases)+1:02}",
                          snapshot=alias,category=category,question=question,answerable=answerable,
                          expected_facts=[fact],evidence=evidence))
    add('I','extension_purpose','What extension method must a custom SigningAlgorithm implement, and how is comparison performed?',
        'Subclasses implement get_signature; verify_signature uses hmac.compare_digest against the generated signature.', [('src/itsdangerous/signer.py',15,28)])
    add('I','security','What does NoneAlgorithm return, and does that constitute cryptographic signing?',
        'Returns empty bytes; its docstring explicitly says it does not perform signing.', [('src/itsdangerous/signer.py',31,37)])
    add('I','portability','Why defer hashlib.sha1 access through _lazy_sha1?',
        'Avoid import-time default failure on FIPS builds lacking SHA1, allowing alternate configuration.', [('src/itsdangerous/signer.py',40,45)])
    add('I','function','How does _make_keys_list distinguish a single key from an iterable?',
        'String/bytes become a one-element byte list; iterable keys are individually converted with want_bytes.', [('src/itsdangerous/signer.py',67,73)])
    add('I','security','Why does Signer reject a separator contained in the base64 alphabet?',
        'Such characters may occur in the signature itself; construction raises ValueError.', [('src/itsdangerous/signer.py',143,151)])
    add('I','key_rotation','Which key does Signer.secret_key expose and how does derive_key choose its default key?',
        'Both use the last/newest entry; explicitly supplied keys are converted to bytes.', [('src/itsdangerous/signer.py',175,180),('src/itsdangerous/signer.py',195,198)])
    add('I','security','Is derive_key intended to strengthen a short password?',
        'No; its documentation recommends large random secret keys and rejects that password-strengthening interpretation.', [('src/itsdangerous/signer.py',182,190)])
    add('I','algorithm','How do the concat, django-concat, hmac and none derivation branches differ?',
        'They hash salt+key, hash salt+signer+key, HMAC the salt, or return the key; unknown methods raise TypeError.', [('src/itsdangerous/signer.py',200,213)])
    add('I','multi_file','How does Signer.get_signature connect key derivation, algorithm output and URL-safe encoding?',
        'Converts value, derives key, calls algorithm.get_signature and base64_encode; encoding produces URL-safe bytes without equals padding.', [('src/itsdangerous/signer.py',215,220),('src/itsdangerous/encoding.py',20,25)])
    add('I','class','What extra diagnostic attributes distinguish BadSignature from BadTimeSignature?',
        'BadSignature stores payload; BadTimeSignature inherits it and adds date_signed.', [('src/itsdangerous/exc.py',22,33),('src/itsdangerous/exc.py',36,57)])
    add('I','encoding','How do int_to_bytes and bytes_to_int remove and restore leading zero bytes?',
        'Pack unsigned big-endian 64-bit data then lstrip zeros; reverse conversion pads on the left to eight bytes.', [('src/itsdangerous/encoding.py',44,54)])
    add('I','fallback_workflow','How does iter_unsigners interpret fallback signer dictionaries versus tuples?',
        'Yields configured signer first; dictionaries use self.signer with those kwargs; tuples supply signer and kwargs; fallback signers iterate keys.', [('src/itsdangerous/serializer.py',287,307)])
    add('I','unsafe_api','What does _loads_unsafe_impl return when invalid-signature data cannot be decoded?',
        'Tries ordinary loads; invalid signatures with no payload return false/none; otherwise attempts payload decoding, returning false/none on BadPayload.', [('src/itsdangerous/serializer.py',377,395)])
    add('I','unanswerable','Which cloud KMS service rotates keys automatically in this deployed application?',
        'No deployed application/KMS configuration is established; do not invent one.', answerable=False)
    add('I','unanswerable','How many real users received expired links during the last production incident?',
        'No incident telemetry or user count is available in this source snapshot.', answerable=False)
    add('R','transport_design','Why keep the HTTPS hostname while dialing a validated IP literal?',
        'Retains Host/SNI/certificate validation while the network backend connects only to approved resolved IPs.', [('backend/app/services/github_transport.py',167,174)])
    add('R','network_security','What happens when a transport request targets a non-allowlisted host or non-443 port?',
        'connect_tcp rejects before DNS/dialing; handle_async_request also rejects unsupported scheme, host, port or authority.', [('backend/app/services/github_transport.py',104,105),('backend/app/services/github_transport.py',199,208)])
    add('R','network_timeout','How is the DNS lookup bounded and how are lookup failures translated?',
        'Uses fail_after when a timeout exists; DNS timeout becomes ConnectTimeout and OSError becomes ConnectError.', [('backend/app/services/github_transport.py',107,120)])
    add('R','reliability','How does TCP dialing preserve one overall timeout across several validated addresses?',
        'Subtracts elapsed time before each address; exhausted budget raises ConnectTimeout; last connection error is propagated.', [('backend/app/services/github_transport.py',132,150),('backend/app/services/github_transport.py',151,164)])
    add('R','archive_security','How is a codeload redirect tied to the requested commit and repository?',
        'Only HTTPS codeload, default/443 authority and exact owner/name legacy.zip or zip commit path are accepted; credentials/query/fragment rejected.', [('backend/app/services/analyzer.py',98,120)])
    add('R','resource_limits','What separate size bounds protect streamed archive data and GitHub metadata?',
        'Archive streaming stops beyond 30 MB; metadata stops beyond 1,000,000 bytes and must decode to a JSON object.', [('backend/app/services/analyzer.py',140,148),('backend/app/services/analyzer.py',151,168)])
    add('R','api_validation','What happens when a modifying request declares a malformed or excessive Content-Length?',
        'Invalid integer yields HTTP 400; above 16,384 bytes yields HTTP 413; received-byte counting also guards streaming bodies.', [('backend/app/main.py',51,77)])
    add('R','response_security','Which security headers does middleware add, and what extra restriction applies to API paths?',
        'nosniff, DENY, no-referrer and disabled camera/microphone/geolocation; /api paths get default-src none and frame-ancestors none.', [('backend/app/main.py',78,84)])
    add('R','api_filtering','How are findings filtered by rule text compared with severity?',
        'Rule uses case-insensitive substring match; severity uses case-insensitive equality; returns filtered items and their total.', [('backend/app/main.py',226,244)])
    add('R','api_search','Does file_tree total mean matched files, and how are query and limit bounded?',
        'total is all snapshot files; returned is filtered count; query casefolded/truncated to 200 chars and limit constrained to 1..2000.', [('backend/app/main.py',191,198)])
    add('R','multi_file_validation','How do repository URL length and Q&A question length differ in request schemas?',
        'AnalyzeRequest URL max 500; QuestionRequest length 3..1000.', [('backend/app/schemas.py',7,8),('backend/app/schemas.py',148,149)])
    add('R','persistence_schema','Which fields are indexed by the initial analysis-history migration?',
        'owner, name, commit_sha, status and analyzed_at; id is primary key and payload is non-null text.', [('backend/migrations/versions/0001_analysis_runs.py',11,21)])
    add('R','ci_dependencies','Which Python/Node versions and backend/frontend checks does the CI workflow declare?',
        'Python 3.13 runs requirements, Ruff and pytest from backend; Node 24 runs npm ci, Prettier and build from frontend.', [('.github/workflows/ci.yml',9,17),('.github/workflows/ci.yml',21,29)])
    add('R','unanswerable','Which deployed OAuth issuer authenticates paid enterprise tenants?',
        'No enterprise tenant OAuth issuer is established by this snapshot.', answerable=False)
    add('R','unanswerable','Which billing subscription plan is assigned to the current production organization?',
        'No billing/account deployment data establishes a plan.', answerable=False)
    add('J','bootstrap_workflow','How does index.html connect the root DOM node to the React StrictMode mount?',
        'HTML declares root and module src/main.jsx; main uses createRoot(root) to render App under StrictMode.', [('index.html',9,12),('src/main.jsx',1,10)])
    add('J','navigation','Does the login page Sign up link navigate to its declared signup route?',
        'Login link uses href #, whereas App declares /signup; the link itself does not target that route.', [('src/pages/LoginPage.jsx',71,74),('src/App.jsx',13,14)])
    add('J','navigation','What destination does the signup page Login link use?',
        'It uses href # rather than an explicit login route.', [('src/pages/SignupPage.jsx',121,124)])
    add('J','security_ui','How does the login password visibility checkbox affect the input type?',
        'Input type switches on showPassword, and checkbox toggles that state; this is UI visibility rather than authentication.', [('src/pages/LoginPage.jsx',43,54),('src/pages/LoginPage.jsx',58,65)])
    add('J','form_ui','How is confirm-password visibility controlled independently?',
        'showConfirmPassword controls its input type and a dedicated checkbox toggles it.', [('src/pages/SignupPage.jsx',82,103)])
    add('J','role_architecture','Is Admin offered by the signup role selector even though an admin dashboard route exists?',
        'Selector offers Candidate and Recruiter only; App independently declares /admin-dashboard. Do not infer access control from this difference.', [('src/pages/SignupPage.jsx',105,117),('src/App.jsx',23,26)])
    add('J','rendering','Which fields of recentApplications are shown as candidate table columns?',
        'Job, company, date and status are rendered by mapping recentApplications.', [('src/pages/CandidateDashboard.jsx',91,112)])
    add('J','rendering','How are candidate notifications turned into visible list items?',
        'notifications.map renders each note in a keyed li inside the notifications panel.', [('src/pages/CandidateDashboard.jsx',115,124)])
    add('J','rendering','Which fields does the recruiter recentApplicants table render?',
        'Name, job, date and status come from each mapped applicant record.', [('src/pages/RecruiterDashboard.jsx',83,104)])
    add('J','capability_limit','Does rendering a shortlisted candidate provide a selection or mutation handler here?',
        'The reviewed block maps candidate values into plain list items; it does not show an interactive selection/mutation handler.', [('src/pages/RecruiterDashboard.jsx',73,81)])
    add('J','status_rendering','How does AdminDashboard choose the color of each system-health entry?',
        'Healthy is green #00b894; every other status is #e17055; values are rendered from systemHealth.', [('src/pages/AdminDashboard.jsx',102,110)])
    add('J','build_configuration','Which Vite plugin is enabled and does the shown config declare an API proxy?',
        'React plugin is enabled; the entire shown Vite config has no API proxy declaration. This does not prove no external service exists elsewhere.', [('vite.config.js',1,7)])
    add('J','lint_configuration','Which source glob and recommended lint configurations are enabled?',
        'JS/JSX files use JS recommended, React hooks flat recommended and React refresh Vite; dist ignored and browser globals/JSX enabled.', [('eslint.config.js',1,21)])
    add('J','unanswerable','Which email service delivers password-reset links, and what retry policy does it use?',
        'The forgot-password link is only a placeholder; no email delivery service or retry policy is established.', [('src/pages/LoginPage.jsx',67,67)],False)
    add('J','unanswerable','Which storage bucket receives uploaded resume documents?',
        'No actual storage bucket or upload implementation is established by this snapshot.', answerable=False)
    assert len(cases) == 45
    benchmark = dict(version=1,status="frozen before retrieval; same-agent authored question holdout, same repositories",
                     snapshots=original['snapshots'],cases=cases)
    target.write_text(json.dumps(benchmark,indent=2)+'\n',encoding='utf-8')
    freeze = dict(frozen_at=datetime.now(UTC).isoformat(),sha256=hashlib.sha256(target.read_bytes()).hexdigest(),
                  questions=45,answerable=39,unanswerable=6,
                  limitation="Only three distinct existing repositories available; no repository-held-out or independent human validation.")
    (folder/'benchmark-freeze.json').write_text(json.dumps(freeze,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(freeze,indent=2))


if __name__ == '__main__':
    main()
