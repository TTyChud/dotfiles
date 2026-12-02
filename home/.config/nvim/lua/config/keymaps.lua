-- Keymaps are automatically loaded on the VeryLazy event
-- Default keymaps that are always set: https://github.com/LazyVim/LazyVim/blob/main/lua/lazyvim/config/keymaps.lua
-- Add any additional keymaps here

-- CursorDance: module lives in lua/config/cursordance.lua, wire it up here
-- so :CursorDance actually exists (this was the "not working" cause).
-- NOTE: Vim user-commands MUST start with uppercase, so lowercase
-- :cursordance can't exist. The cabbrev below lets you type lowercase
-- and it expands to :CursorDance. Single arg = minutes, jump fixed at 2s.
-- :CursorDance 30 == move every 2s for 30 min. Bare :CursorDance == 30 min.
pcall(vim.api.nvim_del_user_command, "CursorDance")
vim.api.nvim_create_user_command("CursorDance", function(opts)
  local minutes = tonumber(opts.fargs[1]) or 30
  require("config.cursordance").dance(minutes, 2)
end, {
  nargs = "?",
  desc = "CursorDance: jump cursor every 2s (:CursorDance [minutes=30])",
  complete = function()
    return { "5", "10", "15", "30", "60" }
  end,
})

pcall(vim.api.nvim_del_user_command, "CursorDanceStop")
vim.api.nvim_create_user_command("CursorDanceStop", function()
  require("config.cursordance").stop()
end, { desc = "CursorDance: stop and restore cursor" })

-- Allow typing lowercase :cursordance (expands to :CursorDance).
vim.cmd("cnoreabbrev cursordance CursorDance")
vim.cmd("cnoreabbrev cursordancestop CursorDanceStop")

vim.keymap.set("n", "<leader>cd", function()
  require("config.cursordance").dance(30, 2)
end, { desc = "CursorDance start (30min/2s)" })
vim.keymap.set("n", "<leader>cS", function()
  require("config.cursordance").stop()
end, { desc = "CursorDance stop" })

vim.keymap.set("n", "<leader>ls", function()
  require("config.lsp").toggle()
end, { desc = "Toggle all LSP clients" })

-- Ctrl+S saves (and format-on-save runs via conform).
vim.keymap.set({ "n", "i", "v" }, "<C-s>", "<cmd>write<cr>", { desc = "Save file" })
