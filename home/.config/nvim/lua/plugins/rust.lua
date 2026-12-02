return {
  -- rust-analyzer is too heavy: never load it.
  { "mrcjkb/rustaceanvim", enabled = false },
  -- Format Rust with rustfmt on save (conform runs on BufWritePre).
  {
    "stevearc/conform.nvim",
    optional = true,
    opts = function(_, opts)
      opts.formatters_by_ft = opts.formatters_by_ft or {}
      opts.formatters_by_ft.rust = { "rustfmt" }
    end,
  },
  {
    "Saecki/crates.nvim",
    opts = function(_, opts)
      opts.lsp = opts.lsp or {}
      opts.lsp.enabled = vim.g.user_lsp_enabled ~= false
    end,
  },
}
