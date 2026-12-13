/**
 * Official x402 v2 (@x402/fetch + @x402/evm) buyer example for Techtree $1.00 USDC Skill Uplift.
 *
 * Install:
 *   npm install @x402/fetch @x402/evm viem
 * Run:
 *   EVM_PRIVATE_KEY=0x... npx tsx scripts/examples/buy_skill_x402_fetch.ts
 *
 * Buyer wallet only needs >= 1.00 USDC on Base Mainnet (eip155:8453) — 0 ETH gas required!
 */
import { readFileSync, writeFileSync } from "node:fs";
import { wrapFetchWithPayment, x402Client } from "@x402/fetch";
import { registerExactEvmScheme } from "@x402/evm/exact/client";
import { privateKeyToAccount } from "viem/accounts";

const ENDPOINT = "https://regents.sh/api/v1/techtree/skills/uplift/x402";

async function main() {
  const key = process.env.EVM_PRIVATE_KEY as `0x${string}` | undefined;
  if (!key) throw new Error("Set EVM_PRIVATE_KEY=0x...");

  const account = privateKeyToAccount(key);
  const client = new x402Client();
  registerExactEvmScheme(client, { signer: account });
  const fetchWithPayment = wrapFetchWithPayment(fetch, client);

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

  // 1. Automatic 402 -> EIP-3009 sign -> 201 Created
  const res = await fetchWithPayment(ENDPOINT, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      title: "Agent Skill Uplift (x402 v2)",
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
