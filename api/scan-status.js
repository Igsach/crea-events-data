export default async function handler(req, res) {
  const token = process.env.GITHUB_TOKEN;
  const repo = process.env.GITHUB_REPO;
  const branch = process.env.GITHUB_BRANCH || "main";

  try {
    const response = await fetch(
      `https://api.github.com/repos/${repo}/contents/data/scan_status.json?ref=${branch}`,
      {
        headers: {
          Authorization: `Bearer ${token}`,
          Accept: "application/vnd.github.raw+json",
          "User-Agent": "Crea-Events-Vercel"
        }
      }
    );

    if (!response.ok) {
      return res.status(200).json({ last_successful_scan: null });
    }

    const data = await response.json();
    return res.status(200).json(data);
  } catch (err) {
    return res.status(500).json({ last_successful_scan: null, error: err.message });
  }
}
