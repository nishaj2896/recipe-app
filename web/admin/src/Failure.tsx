import { ApiError } from "./api";

// A refused write, in the server's own words.
export function Failure({ error }: { error: Error | null }) {
  if (!error) return null;
  const text =
    error instanceof ApiError
      ? error.message
      : "That didn’t go through. Check your connection and try again.";
  return (
    <p className="problem" role="alert">
      {text}
    </p>
  );
}
