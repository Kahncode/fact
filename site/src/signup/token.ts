// The signup's confirmation token: the address, an expiry and whether the person asked to join the beta, signed with
// HMAC-SHA-256 under SUBSCRIBE_SECRET, so /api/confirm needs no database and the wish can be neither added nor removed
// (docs/spec/site.md, Signup). Format: `<address, base64url>.<expiry, unix seconds>.<beta, 1 or 0>.<signature,
// base64url>`.

/** How long a confirmation link holds: 48 hours, in seconds. */
export const TOKEN_LIFETIME = 48 * 60 * 60;

export type Verified =
  { ok: true; email: string; beta: boolean } | { ok: false; reason: "invalid" | "expired" };

const encoder = new TextEncoder();

function toBase64Url(bytes: Uint8Array): string {
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function fromBase64Url(text: string): Uint8Array<ArrayBuffer> | undefined {
  if (!/^[A-Za-z0-9_-]*$/.test(text)) return undefined;
  try {
    const binary = atob(text.replace(/-/g, "+").replace(/_/g, "/"));
    return Uint8Array.from(binary, (char) => char.charCodeAt(0));
  } catch {
    return undefined;
  }
}

async function key(secret: string): Promise<CryptoKey> {
  return crypto.subtle.importKey(
    "raw",
    encoder.encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign", "verify"],
  );
}

function signed(email: string, expires: number, beta: string): Uint8Array<ArrayBuffer> {
  return encoder.encode(`${email}\n${String(expires)}\n${beta}`);
}

/** A token for `email` (and its wish to join the beta) that expires TOKEN_LIFETIME seconds after `now` (milliseconds). */
export async function signToken(
  email: string,
  beta: boolean,
  secret: string,
  now: number,
): Promise<string> {
  const expires = Math.floor(now / 1000) + TOKEN_LIFETIME;
  const wish = beta ? "1" : "0";
  const signature = await crypto.subtle.sign(
    "HMAC",
    await key(secret),
    signed(email, expires, wish),
  );
  return `${toBase64Url(encoder.encode(email))}.${String(expires)}.${wish}.${toBase64Url(new Uint8Array(signature))}`;
}

/** The address and the wish a token was signed for, or why it is refused: a bad signature or shape, or past its expiry. */
export async function verifyToken(token: string, secret: string, now: number): Promise<Verified> {
  const [address, expiry, wish, signature, ...rest] = token.split(".");
  if (
    address === undefined ||
    expiry === undefined ||
    signature === undefined ||
    (wish !== "1" && wish !== "0") ||
    rest.length > 0
  ) {
    return { ok: false, reason: "invalid" };
  }
  const emailBytes = fromBase64Url(address);
  const signatureBytes = fromBase64Url(signature);
  if (!emailBytes || !signatureBytes || !/^\d{1,12}$/.test(expiry))
    return { ok: false, reason: "invalid" };
  const email = new TextDecoder().decode(emailBytes);
  const expires = Number(expiry);
  // the signature first, in constant time (subtle.verify), so a changed expiry reads as tampered, not expired
  const valid = await crypto.subtle.verify(
    "HMAC",
    await key(secret),
    signatureBytes,
    signed(email, expires, wish),
  );
  if (!valid) return { ok: false, reason: "invalid" };
  if (Math.floor(now / 1000) >= expires) return { ok: false, reason: "expired" };
  return { ok: true, email, beta: wish === "1" };
}
