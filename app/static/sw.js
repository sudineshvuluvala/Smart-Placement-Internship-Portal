self.addEventListener("install", (event) => {
    self.skipWaiting();
});
self.addEventListener("fetch", () => {
    // Network-first shell for dynamic Flask pages
});
