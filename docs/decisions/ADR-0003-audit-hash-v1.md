# ADR-0003: Audit hash v1

- **Status:** Accepted for Phase 1A.1.
- **Authority:** Phase 1A owner authorization and the supplied Audit v1 contract.
- **Scope:** Defines the immutable hash payload, digest formula, stored genesis value, and verification behavior for `audit_events`.

## Context

The initial Phase 1A.1 implementation used an ASCII predecessor in the digest preimage, included an extra `v` field in the payload, and stored `NULL` for the first event's predecessor. The audit format must be frozen before events are used as persistent records.

## Decision

1. `audit_events` is one global, append-only chain. Its sequence begins at 1 and increases contiguously. The sequence, not ULID ordering, defines event order.
2. Every event uses `hash_version = 1`. The v1 canonical payload has exactly these fields: `seq`, `id`, `ts`, `actor_kind`, `actor_ref`, `action`, `object_type`, `object_id`, `project_id`, and `details`. `object_id` is required and non-null. `prev_hash`, `hash`, and `hash_version` are not part of the payload.
3. The genesis predecessor is 64 lowercase hexadecimal zeroes. The first stored row contains this explicit value in `prev_hash`.
4. The v1 digest is:

   ```python
   preimage = (
       b"XADB-AUDIT-v1\n"
       + bytes.fromhex(prev_hash_hex)
       + b"\n"
       + canonical_json_bytes(event_payload)
   )
   hash_hex = hashlib.sha256(preimage).hexdigest()
   ```

5. Canonical JSON sorts object keys, removes insignificant whitespace, encodes UTF-8 with `ensure_ascii=False`, and normalizes string keys and values to NFC. Keys that collide after NFC normalization, duplicate keys at JSON input boundaries, NaN, and Infinity are rejected. This implementation does not claim RFC 8785 compliance.
6. Audit timestamps are UTC ISO-8601 strings ending in `Z`. The service allocates each explicit sequence within the caller's `BEGIN IMMEDIATE` transaction and appends using that transaction.
7. `verify_chain()` reads rows in sequence order and rejects gaps, an incorrect genesis or predecessor, unsupported hash versions, malformed events, and digest mismatches at the first invalid sequence. Stored events are never re-hashed to introduce a later hash version.
8. SQLite protects the chain with `BEFORE UPDATE`, `BEFORE DELETE`, and `BEFORE INSERT` triggers. Connections enable `PRAGMA recursive_triggers=ON` so REPLACE conflict handling cannot bypass append-only protection. The insert guard requires the next contiguous sequence, an unused ID, and the current predecessor hash (or genesis).

## Consequences and limits

The chain is tamper-evident, not tamper-proof. A person who can directly modify the database file can disable protections and recompute an unkeyed chain. External anchoring and keyed authentication are outside Phase 1A.1.

Migration `0001_init` records this schema because it has not been applied in a supported application workspace. Existing test migrations run only against isolated temporary databases.
