import { NextResponse } from "next/server";

// AWS Marketplace is an Enterprise integration; without EE this route does not exist.
export async function POST() {
  return NextResponse.json({ detail: "Not found" }, { status: 404 });
}
