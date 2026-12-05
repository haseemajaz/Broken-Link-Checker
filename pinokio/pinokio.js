module.exports = {
  version: "1.0",
  title: "Broken Link Checker",
  description: "Crawl any website and find every broken link, with the page each one was found on. Enter a URL, get a summary and a CSV report. No API keys, runs fully on your machine.",
  icon: "icon.png",
  menu: async (kernel) => {
    let installed = await kernel.exists(__dirname, "env")
    let installing = kernel.running(__dirname, "install.json")
    if (installing) {
      return [{ default: true, icon: "fa-solid fa-plug", text: "Installing", href: "install.json" }]
    } else if (installed) {
      let running = kernel.running(__dirname, "start.json")
      if (running) {
        return [{ default: true, icon: "fa-solid fa-terminal", text: "Running", href: "start.json" }]
      } else {
        return [
          { default: true, icon: "fa-solid fa-power-off", text: "Start", href: "start.json" },
          { icon: "fa-solid fa-arrow-rotate-right", text: "Update", href: "update.json" },
          { icon: "fa-solid fa-trash", text: "Reset", href: "reset.json" }
        ]
      }
    } else {
      return [{ default: true, icon: "fa-solid fa-plug", text: "Install", href: "install.json" }]
    }
  }
}
