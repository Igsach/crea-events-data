export default async function handler(req, res) {
  if (req.method !== "POST") {
    return res.status(405).json({ error: "Method not allowed" });
  }

  const token = process.env.GITHUB_TOKEN;
  const repo = process.env.GITHUB_REPO;
  const branch = process.env.GITHUB_BRANCH || "main";

  const response = await fetch(
    `https://api.github.com/repos/${repo}/actions/workflows/daily_scan.yml/dispatches`,
    {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
        Accept: "application/vnd.github+json",
        "Content-Type": "application/json"
      },
      body: JSON.stringify({ ref: branch })
    }
  );

  if (response.status === 204) {
    return res.status(200).json({ ok: true, message: "Workflow dispatched" });
  }
  return res.status(500).json({ error: "Failed to trigger workflow" });
}
