export function HashText({ value }: { value: string | null | undefined }) {
  return <code className="hash-text">{value ?? "Not available"}</code>;
}
