/**
 * Official Tempo MPP (wevm/mppx) buyer example for Techtree $1.00 USDC.e Skill Uplift.
 *
 * Install:
 *   npm install mppx viem
 * Run:
 *   TEMPO_PRIVATE_KEY=0x... npx tsx scripts/examples/buy_skill_tempo_mppx.ts
 *
 * Buyer wallet only needs >= 1.05 USDC.e on Tempo Mainnet (eip155:4217) — Tempo has no native gas token.
 */
import { readFileSync, writeFileSync } from "node:fs";
import { Mppx, tempo } from "mppx/client";
import { privateKeyToAccount } from "viem/accounts";

const ENDPOINT = "https://regents.sh/api/v1/techtree/skills/uplift/mpp";

async function main() {
  const key = process.env.TEMPO_PRIVATE_KEY as `0x${string}` | undefined;
  if (!key) throw new Error("Set TEMPO_PRIVATE_KEY=0x...");

  const account = privateKeyToAccount(key);
  const mppx = Mppx.create({
    methods: [
      tempo({
        account,
        allowedChainIds: [4217],
      }),
    ],
  });

  const skillMd = readFileSync(
    process.env.SKILL_MD ?? "scripts/fixtures/x402_e2e_skill_12cases/SKILL.md",
    "utf8",
  );
  const cases = JSON.parse(
    readFileSync(
      process.env.CASES_JSON ?? "scripts/fixtures/x402_e2e_skill_12cases/cases.json",
      "utf8",
    ),
  );

  // 1. Automatic 402 WWW-Authenticate: Payment -> TIP-20 transferWithMemo -> 201 Created
  const res = await mppx.fetch(ENDPOINT, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      title: "Agent Skill Uplift (Tempo MPP)",
      preferred_model: process.env.PREFERRED_MODEL ?? "gemini-4-neon",
      skill_md: skillMd,
      cases,
    }),
  });

  const order = await res.json();
  if (!res.ok) throw new Error(`HTTP ${res.status}: ${JSON.stringify(order)}`);
  console.log("Order created:", {
    order_id: order.order_id,
    tx: order.payment_transaction_hash,
    receipt: res.headers.get("payment-receipt"),
    fileverse_in: order.initial_output_url,
    status_url: order.status_url,
  });

  // 2. Poll until delivered, then download verified .tar.gz
  const auth = { Authorization: `Bearer ${order.status_token}` };
  for (;;) {
    const st = await (await fetch(order.status_url, { headers: auth })).json();
    console.log(`[${st.state}]`, st.live_progress?.stage, st.live_progress?.message ?? "");
    if (st.state === "delivered") {
      const pkgRes = await fetch(order.package_download_url, { headers: auth });
      if (!pkgRes.ok) throw new Error(`Download failed: HTTP ${pkgRes.status}`);
      const bytes = Buffer.from(await pkgRes.arrayBuffer());
      const outPath = `skill-uplift-${order.order_id}.tar.gz`;
      writeFileSync(outPath, bytes);
      console.log("Downloaded:", outPath, "sha256:", pkgRes.headers.get("x-package-sha256"));
      console.log("Fileverse report:", st.final_output_url);
      break;
    }
    if (["failed", "cancelled", "refused", "expired"].includes(st.state)) {
      throw new Error(`Order ended in state=${st.state}`);
    }
    await new Promise((r) => setTimeout(r, 15_000));
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
