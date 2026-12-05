# Open Decisions Register

| ID | Decision | Status | Evidence required |
|---|---|---|---|
| OD-001 | Legal stewardship structure | Open | Multi-jurisdiction legal review |
| OD-002 | Code/specification licenses | Open | IP and ecosystem review |
| OD-003 | Identity approach | Partially implemented | Single-owner Argon2id + opaque sessions exist locally; multi-user identity, recovery, MFA and federation identity require privacy/security review |
| OD-004 | Encryption/key recovery | Partially implemented | Encrypted SQLite backups use scrypt + AES-256-GCM; owner-held passphrase has no application escrow or recovery. Owner must decide whether this is the accepted 0.1 policy or whether a recovery mechanism is required |
| OD-005 | Formal knowledge schema | Draft | Prototype and interoperability tests |
| OD-006 | Agent policy language | Open | Threat model and runtime prototype |
| OD-007 | Funding and hosting sustainability | Open | Cost model and public consultation |
| OD-008 | Governance representation/voting | Open | Stakeholder research and anti-capture analysis |
| OD-009 | Retention and deletion guarantees | Open | Legal and technical review |
| OD-010 | PICKLANG/PROLEPSIS integration | Open | Repository audit and adapter prototypes |
| OD-011 | Model provider activation and data-transfer consent | Open | Provider terms, data-classification review, user disclosure and opt-in UX |

Do not turn an open decision into a settled fact merely to make a roadmap look complete.


## OD-004 implementation update — 2026-12-05

Password-encrypted SQLite backup creation, verification and restore are implemented. Encrypted restore creates an encrypted pre-restore safety copy before replacing the active database. The passphrase is not stored by HUMANITY OS and cannot be recovered by the application. This closes the encrypted-backup implementation gap, but it does not settle the owner-facing key-recovery policy; that remains a deliberate owner decision.
