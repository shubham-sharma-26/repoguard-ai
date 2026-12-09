export type PreviewRequest = { command: string };

export async function submitPreview(command: string): Promise<unknown> {
  const request: PreviewRequest = { command };
  const response = await fetch("/previews", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(request),
  });
  return response.json();
}
