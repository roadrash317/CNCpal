// CNCpal app configuration. The anon (public) key only lets the app call the read-only query
// functions (search, overview, speeds); the tables stay closed. Find it in the Supabase dashboard:
// Project Settings > API keys > publishable key (or the legacy anon public key).
window.CNCPAL_CONFIG = {
  supabaseUrl: "https://utpzrxdomkvsricmajjx.supabase.co",
  anonKey: "sb_publishable_EmQFRUK0HTUDmen3DiThNA_VcThk0vv"
};
