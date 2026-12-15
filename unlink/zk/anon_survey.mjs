// Anonymous survey participation with a real Semaphore V4 proof flow.
// Synthetic data only. Never prints identity secrets (private keys / secret scalars).
//
// Run: node anon_survey.mjs
import { createHash, randomBytes } from "node:crypto";
import { existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { Identity, Group, generateProof, verifyProof } from "@semaphore-protocol/core";

const t = {};
const time = async (label, fn) => {
  const s = performance.now();
  const r = await fn();
  t[label] = Math.round(performance.now() - s);
  return r;
};

// Server-selected scope. Encoded as a BigInt of its UTF-8 bytes (26 bytes < 32, fits the field).
const SCOPE_LABEL = "greater-wellbeing-2026-W50";
const toFieldFromText = (s) => BigInt("0x" + Buffer.from(s, "utf8").toString("hex"));
const SCOPE = toFieldFromText(SCOPE_LABEL);

// Submission commitment: SHA-256(salt || canonical answers JSON) as a BigInt.
// Semaphore hashes the message into the field inside generateProof, so 256 bits is fine.
const canonical = (obj) =>
  JSON.stringify(Object.keys(obj).sort().reduce((o, k) => ((o[k] = obj[k]), o), {}));
function commitSubmission(answers) {
  const salt = randomBytes(32).toString("hex");
  const digest = createHash("sha256").update(salt + canonical(answers)).digest("hex");
  return { salt, digest, message: BigInt("0x" + digest) };
}

// --- Verifier ("server") state ---
const spentNullifiers = new Map(); // scope string -> Set of nullifier strings
let APPROVED_ROOT; // root of the enrolled-members group, fixed when the survey opens

async function acceptSubmission(proof, expectedMessage) {
  const reasons = [];
  if (String(proof.scope) !== SCOPE.toString()) reasons.push("wrong_scope");
  if (String(proof.merkleTreeRoot) !== APPROVED_ROOT.toString()) reasons.push("unauthorized_root");
  if (expectedMessage !== undefined && String(proof.message) !== expectedMessage.toString())
    reasons.push("message_mismatch");
  let valid = false;
  try {
    valid = await verifyProof(proof);
  } catch (e) {
    reasons.push("verify_error:" + e.message);
  }
  if (!valid) reasons.push("invalid_proof");
  const spent = spentNullifiers.get(String(proof.scope)) ?? new Set();
  if (spent.has(String(proof.nullifier))) reasons.push("nullifier_reused");
  const accepted = reasons.length === 0;
  if (accepted) {
    spent.add(String(proof.nullifier));
    spentNullifiers.set(String(proof.scope), spent);
  }
  return { accepted, valid, reasons };
}

// Artifacts: if SEMAPHORE_ARTIFACTS_DIR holds semaphore-<depth>.wasm/.zkey (e.g. extracted from the
// official npm package @zk-kit/semaphore-artifacts@4.13.0), use them; otherwise generateProof
// auto-downloads from https://snark-artifacts.pse.dev into the OS tmp folder.
const LOCAL_ART = process.env.SEMAPHORE_ARTIFACTS_DIR || new URL("./artifacts", import.meta.url).pathname;
const artifactDir = LOCAL_ART || `${tmpdir()}/snark-artifacts`;
const artifactsCachedBefore = existsSync(artifactDir);
let artifactSource = LOCAL_ART ? "local:" + LOCAL_ART : "auto-download:snark-artifacts.pse.dev";
function prove(identity, group, message, scope) {
  const depth = group.depth;
  if (LOCAL_ART) {
    const wasm = `${LOCAL_ART}/semaphore-${depth}.wasm`;
    const zkey = `${LOCAL_ART}/semaphore-${depth}.zkey`;
    if (!existsSync(wasm) || !existsSync(zkey)) throw new Error(`missing artifacts for depth ${depth} in ${LOCAL_ART}`);
    return generateProof(identity, group, message, scope, depth, { wasm, zkey });
  }
  return generateProof(identity, group, message, scope);
}

const tests = {};
const notes = {};
try {
  // Three synthetic enrolled members.
  const members = [new Identity(), new Identity(), new Identity()];
  const group = new Group(members.map((m) => m.commitment));
  APPROVED_ROOT = group.root;

  const answersA = { q1_wellbeing: 4, q2_felt_safe_at_events: "yes", q3_would_recommend: true };
  const subA = commitSubmission(answersA);

  // 1. First submission
  const proofA = await time("generate_proof_first_ms", () =>
    prove(members[0], group, subA.message, SCOPE)
  );
  const r1 = await time("verify_proof_first_ms", () => acceptSubmission(proofA, subA.message));
  tests.first_submission_accepted = r1.accepted && r1.valid;
  notes.first_submission = r1.reasons;

  // 2. Replay: same identity, same scope, different answers -> same nullifier
  const subA2 = commitSubmission({ ...answersA, q1_wellbeing: 1 });
  const proofA2 = await time("generate_proof_replay_ms", () =>
    prove(members[0], group, subA2.message, SCOPE)
  );
  const r2 = await acceptSubmission(proofA2, subA2.message);
  tests.replay_rejected =
    !r2.accepted && r2.valid && proofA2.nullifier === proofA.nullifier && r2.reasons.includes("nullifier_reused");
  notes.replay = r2.reasons;

  // 3. Altered message: tamper proof.message, keep points
  const sub3 = commitSubmission({ q1_wellbeing: 5, q2_felt_safe_at_events: "no", q3_would_recommend: false });
  const proof3 = await prove(members[1], group, sub3.message, SCOPE);
  const tampered = { ...proof3, message: (BigInt(proof3.message) + 1n).toString() };
  const v3 = await verifyProof(tampered);
  const r3 = await acceptSubmission(tampered, sub3.message);
  tests.altered_message_rejected = v3 === false && !r3.accepted;
  notes.altered_message = { verifyProof: v3, reasons: r3.reasons };

  // 4. Wrong scope: valid proof for a different scope
  const otherScope = toFieldFromText("greater-wellbeing-2026-W49");
  const sub4 = commitSubmission(answersA);
  const proof4 = await prove(members[1], group, sub4.message, otherScope);
  const r4 = await acceptSubmission(proof4, sub4.message);
  tests.wrong_scope_rejected = r4.valid && !r4.accepted && r4.reasons.includes("wrong_scope");
  notes.wrong_scope = r4.reasons;

  // 5. Unauthorized root: outsider proves membership in a different group
  const outsider = new Identity();
  const rogueGroup = new Group([outsider.commitment, new Identity().commitment, new Identity().commitment]);
  const sub5 = commitSubmission(answersA);
  const proof5 = await prove(outsider, rogueGroup, sub5.message, SCOPE);
  const r5 = await acceptSubmission(proof5, sub5.message);
  tests.unauthorized_root_rejected =
    r5.valid && !r5.accepted && r5.reasons.includes("unauthorized_root") && rogueGroup.root !== APPROVED_ROOT;
  notes.unauthorized_root = r5.reasons;

  // 6. Second member accepted once (member[1] has not yet had an accepted proof in SCOPE)
  const sub6 = commitSubmission({ q1_wellbeing: 3, q2_felt_safe_at_events: "yes", q3_would_recommend: true });
  const proof6 = await time("generate_proof_second_member_ms", () =>
    prove(members[1], group, sub6.message, SCOPE)
  );
  const r6 = await time("verify_proof_second_member_ms", () => acceptSubmission(proof6, sub6.message));
  const r6b = await acceptSubmission(proof6, sub6.message);
  tests.second_member_accepted =
    r6.accepted && !r6b.accepted && proof6.nullifier !== proofA.nullifier;
  notes.second_member = { first: r6.reasons, resubmit: r6b.reasons };
} catch (e) {
  notes.error = { message: e.message, cause: e.cause ? String(e.cause) : undefined };
}

const expected = [
  "first_submission_accepted",
  "replay_rejected",
  "altered_message_rejected",
  "wrong_scope_rejected",
  "unauthorized_root_rejected",
  "second_member_accepted",
];
for (const k of expected) tests[k] = tests[k] === true;
const allPass = expected.every((k) => tests[k]);

console.log(
  JSON.stringify(
    {
      scope_label: SCOPE_LABEL,
      group_size: 3,
      
      tests,
      notes,
      timings_ms: t,
      spent_nullifier_count: spentNullifiers.get(SCOPE.toString())?.size ?? 0,
      artifacts: { source: artifactSource, dir: artifactDir, cached_before_run: artifactsCachedBefore, present_after_run: existsSync(artifactDir) },
    },
    null,
    2
  )
);
if (allPass) {
  console.log("ALL_PASS");
  process.exit(0);
}
process.exit(1);
