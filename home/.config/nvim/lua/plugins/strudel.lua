return {
  "gruvw/strudel.nvim",
  build = "npm install puppeteer@25.11.0",
  config = function()
    require("strudel").setup({
      browser_exec_path = "/usr/bin/chromium",
    })
  end,
}
