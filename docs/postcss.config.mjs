import islandsSiblings from './src/lh/postcss/islands-siblings.cjs'

export default {
  plugins: [(await import('@tailwindcss/postcss')).default(), islandsSiblings()],
}
