/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      colors: {
        // Option 1 - Deep Slate. Swap these values to test the next theme.
        'bg-default': '#0F172A',
        'bg-card': '#1E293B',
        'text-main': '#F1F5F9',
        'text-secondary': '#94A3B8',
        'border-default': '#334155',
        accent: '#4F46E5',
      },
    },
  },
}
