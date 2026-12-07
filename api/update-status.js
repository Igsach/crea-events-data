export default async function handler(req, res) {
  if (req.method !== "POST") {
    return res.status(405).json({ error: "Method not allowed" });
  }

  const token = process.env.GITHUB_TOKEN;
  const repo = process.env.GITHUB_REPO;
  const branch = process.env.GITHUB_BRANCH || "main";
  const filePath = "data/user_status.json";

  try {
    const { event_id, saved, status, updated_at } = req.body;
    if (!event_id) {
      return res.status(400).json({ error: "Missing event_id" });
    }

    // 1. Fetch existing user_status.json and its SHA from GitHub
    const getRes = await fetch(
      `https://api.github.com/repos/${repo}/contents/${filePath}?ref=${branch}`,
      {
        headers: {
          Authorization: `Bearer ${token}`,
          Accept: "application/vnd.github+json",
          "User-Agent": "Crea-Events-Vercel"
        }
      }
    );

    let sha = undefined;
    let currentJson = { statuses: {} };

    if (getRes.ok) {
      const fileData = await getRes.json();
      sha = fileData.sha;
      const decoded = Buffer.from(fileData.content, "base64").toString("utf-8");
      currentJson = JSON.parse(decoded || '{"statuses":{}}');
      if (!currentJson.statuses) currentJson.statuses = {};
    }

    // 2. Update the specific event status
    currentJson.statuses[event_id] = {
      saved: Boolean(saved),
      status: status || "not_registered",
      updated_at: updated_at || new Date().toISOString()
    };

    // 3. Commit updated JSON back to Private GitHub Repo
    const encodedContent = Buffer.from(JSON.stringify(currentJson, null, 2)).toString("base64");
    const putRes = await fetch(
      `https://api.github.com/repos/${repo}/contents/${filePath}`,
      {
        method: "PUT",
        headers: {
          Authorization: `Bearer ${token}`,
          Accept: "application/vnd.github+json",
          "Content-Type": "application/json",
          "User-Agent": "Crea-Events-Vercel"
        },
        body: JSON.stringify({
          message: `chore(status): update ${event_id} via Crea Events UI`,
          content: encodedContent,
          sha,
          branch
        })
      }
    );

    if (!putRes.ok) {
      const errText = await putRes.text();
      return res.status(500).json({ error: "GitHub commit failed", details: errText });
    }

    return res.status(200).json({ ok: true, status: currentJson.statuses[event_id] });
  } catch (err) {
    return res.status(500).json({ error: err.message });
  }
}
