export async function checkPolicy(req) {
  const response = await fetch("http://localhost:3002/check-policy", {
    method: "POST",
    headers: {
      "Content-Type": "application/json"
    },
    body: JSON.stringify(req)
  });

  return response.json();
}
