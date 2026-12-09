return {
  {
    "RedsXDD/neopywal.nvim",
    name = "neopywal",
    lazy = false,
    priority = 1000,
  },
  {
    "LazyVim/LazyVim",
    opts = {
      colorscheme = function()
        -- "warn" hides the info popup shown on every wallpaper-driven recompile.
        require("neopywal").setup({ notify = "warn" })
        vim.cmd.colorscheme("neopywal")
      end,
    },
  },
}
