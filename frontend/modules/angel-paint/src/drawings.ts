export interface DrawingTemplate {
  id: string
  title: string
  color: string
  outline: string
  accent: string
}

export const DRAWINGS: DrawingTemplate[] = [
  { id: 'tabby-cat', title: 'Котик', color: 'tabby-cat.png', outline: 'tabby-cat-outline.png', accent: '#ee91af' },
  { id: 'snack-bag', title: 'Снэк', color: 'snack-bag.png', outline: 'snack-bag-outline.png', accent: '#f6b766' },
  { id: 'happy-daisy', title: 'Ромашка', color: 'happy-daisy.png', outline: 'happy-daisy-outline.png', accent: '#d4a8f7' },
  { id: 'her', title: 'Портрет', color: 'her-transparent.png', outline: 'her-outline-transparent.png', accent: '#d99578' }
]

