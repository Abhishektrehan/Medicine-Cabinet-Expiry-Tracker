// GitHub Pages has no Flask API, so provide a browser-local API there.
// On localhost the normal Flask API remains in use.
(() => {
  const localHosts = new Set(["localhost", "127.0.0.1"]);
  if (location.protocol !== "https:" || localHosts.has(location.hostname)) return;

  const nativeFetch = window.fetch.bind(window);
  const storageKey = `medicine-cabinet-pages:${location.pathname.split("/").filter(Boolean)[0] || "root"}`;
  const readStore = () => {
    try {
      const saved = JSON.parse(localStorage.getItem(storageKey) || "null");
      if (saved && Array.isArray(saved.medicines)) return saved;
    } catch {}
    return { medicines: [], people: [{ id: 1, name: "Me", allergies: "" }], trash: [], history: [], nextMedicine: 1, nextPerson: 2, nextTrash: 1 };
  };
  let store = readStore();
  const save = () => localStorage.setItem(storageKey, JSON.stringify(store));
  const json = (value, status = 200) => new Response(JSON.stringify(value), {
    status,
    headers: { "Content-Type": "application/json" }
  });
  const bodyOf = init => {
    try { return JSON.parse(init?.body || "{}"); } catch { return {}; }
  };
  const asBoolean = value => typeof value === "string" ? ["1", "true", "yes", "on"].includes(value.trim().toLowerCase()) : Boolean(value);
  const expiryDate = value => {
    const text = String(value || "");
    const month = text.match(/^(\d{4})-(\d{2})$/);
    if (!month) return text;
    const last = new Date(Number(month[1]), Number(month[2]), 0).getDate();
    return `${month[1]}-${month[2]}-${String(last).padStart(2, "0")}`;
  };
  const withStatus = medicine => {
    const today = new Date();
    const expiry = new Date(`${medicine.expiry}T00:00:00`);
    const days = Math.round((Date.UTC(expiry.getFullYear(), expiry.getMonth(), expiry.getDate()) - Date.UTC(today.getFullYear(), today.getMonth(), today.getDate())) / 86400000);
    const person = store.people.find(item => item.id === medicine.person_id);
    return { ...medicine, person_name: person?.name || "", days_left: days, status: days < 0 ? "expired" : days <= 30 ? "soon" : "ok", low: medicine.quantity <= medicine.low_stock };
  };
  const createMedicine = item => {
    const medicine = {
      id: store.nextMedicine++, name: String(item.name || "").trim(), dosage: item.dosage || "",
      quantity: Math.max(0, Number(item.quantity ?? 1)), expiry: expiryDate(item.expiry), notes: item.notes || "",
      category: item.category || "Tablet", location: item.location || "", low_stock: Math.max(0, Number(item.low_stock ?? 5)),
      image: item.image || "", batch_number: item.batch_number || "", price: Number(item.price || 0), brand: item.brand || "",
      prescription: asBoolean(item.prescription), person_id: Number(item.person_id) || null, reminder_times: item.reminder_times || "",
      barcode: item.barcode || ""
    };
    if (item.person_name && !medicine.person_id) {
      let person = store.people.find(candidate => candidate.name.toLowerCase() === String(item.person_name).toLowerCase());
      if (!person) { person = { id: store.nextPerson++, name: String(item.person_name), allergies: "" }; store.people.push(person); }
      medicine.person_id = person.id;
    }
    return medicine;
  };

  const offlineFetch = async (input, init = {}) => {
    const url = new URL(typeof input === "string" ? input : input.url, location.href);
    if (!url.pathname.includes("/api/")) return nativeFetch(input, init);
    const path = url.pathname.slice(url.pathname.indexOf("/api/"));
    const method = (init.method || (typeof input === "object" && input.method) || "GET").toUpperCase();
    const payload = bodyOf(init);

    if (path === "/api/session" && method === "GET") return json({ user: { id: 1, name: "This browser", email: "local" } });
    if (path === "/api/logout" && method === "POST") return json({ ok: true });
    if (path === "/api/medicines" && method === "GET") return json(store.medicines.map(withStatus));
    if (path === "/api/medicines" && method === "POST") {
      if (!String(payload.name || "").trim() || !payload.expiry) return json({ error: "Enter a medicine name and expiry month." }, 400);
      const medicine = createMedicine(payload); store.medicines.push(medicine); save(); return json(withStatus(medicine), 201);
    }
    if (path === "/api/import" && method === "POST") {
      if (!Array.isArray(payload)) return json({ error: "Expected a list of medicines." }, 400);
      let imported = 0;
      for (const item of payload) if (item?.name && item?.expiry) { store.medicines.push(createMedicine(item)); imported++; }
      save(); return json({ imported }, 201);
    }
    if (path === "/api/people" && method === "GET") return json(store.people);
    if (path === "/api/people" && method === "POST") {
      const name = String(payload.name || "").trim();
      if (!name) return json({ error: "Enter a family member name." }, 400);
      const person = { id: store.nextPerson++, name, allergies: String(payload.allergies || "") };
      store.people.push(person); save(); return json(person, 201);
    }
    if (path === "/api/trash" && method === "GET") return json(store.trash);
    if (path === "/api/history" && method === "GET") return json(store.history.slice().reverse());
    if (/^\/api\/barcode\/\d+$/.test(path)) return json({ medicine: null });

    let match = path.match(/^\/api\/medicines\/(\d+)(?:\/(use))?$/);
    if (match) {
      const id = Number(match[1]), medicine = store.medicines.find(item => item.id === id);
      if (method === "PUT" && medicine) {
        Object.assign(medicine, payload, { id, expiry: expiryDate(payload.expiry), person_id: Number(payload.person_id) || null });
        save(); return json(withStatus(medicine));
      }
      if (method === "DELETE" && medicine) {
        store.medicines = store.medicines.filter(item => item.id !== id);
        const entry = { id: store.nextTrash++, medicine_json: JSON.stringify(medicine), deleted_at: new Date().toLocaleString() };
        store.trash.push(entry); save(); return json({ ok: true, trash_id: entry.id });
      }
      if (method === "POST" && match[2] === "use" && medicine) {
        if (medicine.quantity < 1) return json({ error: "No units remaining." }, 400);
        medicine.quantity--;
        store.history.push({ medicine_name: medicine.name, taken_at: new Date().toISOString().replace("T", " ").slice(0, 19) });
        save(); return json(withStatus(medicine));
      }
    }
    match = path.match(/^\/api\/people\/(\d+)$/);
    if (match && method === "PUT") {
      const person = store.people.find(item => item.id === Number(match[1]));
      if (!person) return json({ error: "Profile not found." }, 404);
      person.allergies = String(payload.allergies || ""); save(); return json({ ok: true });
    }
    match = path.match(/^\/api\/trash\/(\d+)(?:\/(restore))?$/);
    if (match) {
      const id = Number(match[1]), index = store.trash.findIndex(item => item.id === id);
      if (index < 0) return json({ error: "Trash item not found." }, 404);
      if (method === "POST" && match[2] === "restore") {
        const entry = store.trash.splice(index, 1)[0];
        const medicine = JSON.parse(entry.medicine_json); medicine.id = store.nextMedicine++;
        store.medicines.push(medicine); save(); return json({ ok: true });
      }
      if (method === "DELETE") { store.trash.splice(index, 1); save(); return json({ ok: true }); }
    }
    return json({ error: "Not found." }, 404);
  };

  window.fetch = offlineFetch;
  document.addEventListener("DOMContentLoaded", () => {
    const name = document.getElementById("userName");
    const logout = document.getElementById("logoutBtn");
    const subtitle = document.querySelector("header small");
    if (name) name.textContent = "This browser";
    if (logout) logout.hidden = true;
    if (subtitle) subtitle.textContent = "Your data is saved in this browser only";
  });
})();
