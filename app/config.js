// CNCpal app configuration. The anon (public) key only lets the app call the read-only query
// functions (search, overview, speeds); the tables stay closed. Find it in the Supabase dashboard:
// Project Settings > API > Project API keys > anon public.
window.CNCPAL_CONFIG = {
  supabaseUrl: "https://utpzrxdomkvsricmajjx.supabase.co",
  anonKey: "PASTE-THE-ANON-PUBLIC-KEY-HERE"
};
