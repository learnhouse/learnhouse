import { NextResponse } from "next/server";

// AWS Marketplace is an Enterprise integration; without EE these routes do not exist.
const notFound = () => NextResponse.json({ detail: "Not found" }, { status: 404 });

export async function GET() {
  return notFound();
}

export async function POST() {
  return notFound();
}
