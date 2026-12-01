"use client";

export default function GlobalError({ error }: { error: Error & { digest?: string } }) {
  return (
    <html lang="en">
      <body>
        <h2>Something went wrong.</h2>
        <pre style={{ whiteSpace: "pre-wrap", fontSize: 12 }}>{error.message}{"\n"}{error.stack}</pre>
      </body>
    </html>
  );
}
