// Tailwind v4 is handled by the @tailwindcss/vite plugin (see vite.config.js),
// not via PostCSS. No PostCSS plugins are needed here — keeping this empty
// avoids loading tailwindcss/autoprefixer as PostCSS plugins (autoprefixer
// isn't installed, and v4's plugin name differs).
export default {
  plugins: {},
}
