local M = {}

local function config_names()
  local names = {}
  local enabled = vim.lsp._enabled_configs
  if type(enabled) == "table" then
    for name in pairs(enabled) do
      names[#names + 1] = name
    end
  end
  if #names == 0 then
    for _, client in ipairs(vim.lsp.get_clients()) do
      if not vim.tbl_contains(names, client.name) then
        names[#names + 1] = client.name
      end
    end
  end
  table.sort(names)
  return names
end

M.configs = {}

M.config_names = function()
  return config_names()
end

M.stop_clients = function()
  for _, client in ipairs(vim.lsp.get_clients()) do
    pcall(function()
      client:stop()
    end)
  end
end

M.disable = function()
  vim.g.user_lsp_enabled = false
  M.configs = config_names()
  for _, name in ipairs(M.configs) do
    pcall(vim.lsp.enable, name, false)
  end
  M.stop_clients()
end

M.enable = function()
  vim.g.user_lsp_enabled = true
  local names = M.configs
  if #names == 0 then
    names = config_names()
  end
  M.configs = names
  for _, name in ipairs(names) do
    pcall(vim.lsp.enable, name, true)
  end
  vim.cmd("silent doautoall FileType")
end

M.toggle = function()
  if vim.g.user_lsp_enabled == false then
    M.enable()
  else
    M.disable()
  end
end

pcall(vim.api.nvim_del_user_command, "LspToggle")
vim.api.nvim_create_user_command("LspToggle", M.toggle, { desc = "Toggle all LSP clients" })

return M
