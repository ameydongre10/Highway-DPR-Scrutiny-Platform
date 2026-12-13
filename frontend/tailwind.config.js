/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      fontFamily: {
        sans: ['"IBM Plex Sans"', 'system-ui', 'sans-serif'],
        mono: ['"IBM Plex Mono"', 'ui-monospace', 'monospace'],
      },
      colors: {
        nhai: {
          navy: '#0F2942',
          blue: '#1D4ED8',
          slate: '#334155',
          border: '#CBD5E1',
          surface: '#F8FAFC',
        },
      },
    },
  },
  plugins: [],
}
