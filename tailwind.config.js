/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ['./frontend/index.html', './frontend/app.js'],
  theme: {
    extend: {
      colors: {
        ink: '#12081f', plum: '#1b0f2e', grape: '#271544', edge: '#3a2362',
        violet: '#8b5cf6', lilac: '#c4b5fd', mist: '#e9defb', dim: '#9a86c4',
        rose: '#fb7185', mint: '#4ade80',
      },
    },
  },
};
