// Construct against the app's configured origin and a scoped Supabase browser client.
export function createBetaAuth(auth, origin) {
  const redirectTo = new URL("/beta-auth.html", origin).href;
  return {
    recoverPassword(email) {
      return auth.resetPasswordForEmail(email, { redirectTo });
    },
    completePasswordChange(password) {
      // The recovery callback must establish a valid Supabase session first.
      return auth.updateUser({ password });
    },
    async switchAccount(credentials) {
      const { error } = await auth.signOut({ scope: "local" });
      if (error) throw error;
      return auth.signInWithPassword(credentials);
    },
  };
}
