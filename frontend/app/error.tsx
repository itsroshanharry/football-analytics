"use client";

// Shown if the page throws while rendering: the message, and a way to recover.
export default function Error({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return (
    <div style={{ padding: 24 }}>
      <h2>Something went wrong in the page.</h2>
      <pre style={{ whiteSpace: "pre-wrap", fontSize: 12 }}>{error.message}{"\n"}{error.stack}</pre>
      <button className="btn" onClick={() => reset()}>Try again</button>
    </div>
  );
}
