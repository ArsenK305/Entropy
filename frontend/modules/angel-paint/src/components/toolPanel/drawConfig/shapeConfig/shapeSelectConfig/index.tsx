import React, { useEffect, useRef, useState } from 'react'
import useShapeStore from '@/store/shape'
import { useTranslation } from 'react-i18next'

import {
  Angry,
  Annoyed,
  ArrowDownUp,
  Badge,
  Circle,
  CircleQuestionMark,
  Cloud,
  Flame,
  Folder,
  Frown,
  Heart,
  Hexagon,
  Info,
  Laugh,
  Meh,
  Minus,
  Moon,
  Pentagon,
  MessageCircle,
  MessageSquare,
  Smile,
  Sparkle,
  Square,
  Star,
  Trash2,
  Triangle,
  Zap
} from 'lucide-react'
import { SHAPE_ELEMENT_CUSTOM_TYPE } from '@/constants'

const DEFAULT_SHAPE_ICON = [
  {
    type: SHAPE_ELEMENT_CUSTOM_TYPE.SHAPE_LINE,
    iconName: 'Minus'
  },
  {
    type: SHAPE_ELEMENT_CUSTOM_TYPE.SHAPE_ARROW_LINE,
    iconName: 'ArrowDownUp'
  },
  {
    type: SHAPE_ELEMENT_CUSTOM_TYPE.SHAPE_RECTANGLE,
    iconName: 'Square'
  },
  {
    type: SHAPE_ELEMENT_CUSTOM_TYPE.SHAPE_CIRCLE,
    iconName: 'Circle'
  },
  {
    type: SHAPE_ELEMENT_CUSTOM_TYPE.SHAPE_TRIANGLE,
    iconName: 'Triangle'
  },
  {
    type: SHAPE_ELEMENT_CUSTOM_TYPE.SHAPE_PENTAGON,
    iconName: 'Pentagon'
  },
  {
    type: SHAPE_ELEMENT_CUSTOM_TYPE.SHAPE_HEXAGON,
    iconName: 'Hexagon'
  }
]

type LucideIconComponent = React.ComponentType<{
  size?: number
  color?: string
  className?: string
}>

const DEFAULT_ICON_COMPONENTS: Record<string, LucideIconComponent> = {
  Minus,
  ArrowDownUp,
  Square,
  Circle,
  Triangle,
  Pentagon,
  Hexagon,
  MessageCircle,
  MessageSquare,
  Cloud,
  Badge,
  Heart,
  Zap,
  Flame,
  Moon,
  Folder,
  Sparkle,
  Star,
  Angry,
  Annoyed,
  Laugh,
  Meh,
  Frown,
  Smile
}

const ShapeSelectConfig = () => {
  const {
    currentShapeIcon,
    shapeIconList,
    addShapeIcon,
    updateCurrentShapeIcon,
    deleteShapeIcon
  } = useShapeStore()
  const { t } = useTranslation()
  const [iconName, setIconName] = useState('')
  const [tipMessage, setTipMessage] = useState('')
  const [isDragging, setIsDragging] = useState(false)
  const [draggedIcon, setDraggedIcon] = useState<string | null>(null)
  const [lucideIcons, setLucideIcons] = useState<Record<string, LucideIconComponent> | null>(null)
  const lucideIconsRef = useRef(lucideIcons)
  const hasUnknownIcons = shapeIconList.some((icon) => !DEFAULT_ICON_COMPONENTS[icon])

  const loadLucideIcons = async () => {
    if (lucideIconsRef.current) {
      return lucideIconsRef.current
    }

    const icons = await import('lucide-react')
    const loaded = icons as unknown as NonNullable<typeof lucideIcons>
    lucideIconsRef.current = loaded
    setLucideIcons(loaded)
    return loaded
  }

  useEffect(() => {
    if (!hasUnknownIcons) {
      return
    }
    let cancelled = false
    import('lucide-react')
      .then((icons) => {
        if (cancelled) {
          return
        }
        const loaded = icons as unknown as NonNullable<typeof lucideIcons>
        lucideIconsRef.current = loaded
        setLucideIcons(loaded)
      })
      .catch((error) => {
        console.warn('Failed to load Lucide icons', error)
      })
    return () => {
      cancelled = true
    }
  }, [hasUnknownIcons])

  const convertToPascalCase = (name: string): string => {
    if (name.includes('-')) {
      return name
        .split('-')
        .map((word) => word.charAt(0).toUpperCase() + word.slice(1).toLowerCase())
        .join('')
    }
    if (name.charAt(0) === name.charAt(0).toLowerCase()) {
      return name.charAt(0).toUpperCase() + name.slice(1)
    }
    return name
  }

  const validateAndLoadIcon = async () => {
    if (!iconName.trim()) {
      setTipMessage(t('graphInput.graphInputTip') as string)
      return
    }

    const pascalCaseName = convertToPascalCase(iconName.trim())
    let icons: NonNullable<typeof lucideIcons>
    try {
      icons = await loadLucideIcons()
    } catch (error) {
      console.warn('Failed to load Lucide icons', error)
      setTipMessage(t('graphInput.addFailed') as string)
      return
    }
    const IconComponent = icons[pascalCaseName]
    if (IconComponent) {
      addShapeIcon(pascalCaseName)
      setTipMessage(t('graphInput.addSuccess') as string)
    } else {
      setTipMessage(t('graphInput.addFailed') as string)
    }
  }

  const handleKeyPress = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter') {
      validateAndLoadIcon()
    }
  }

  // Drag start
  const handleDragStart = (e: React.DragEvent, icon: string) => {
    setIsDragging(true)
    setDraggedIcon(icon)
    e.dataTransfer.setData('text/plain', icon)
  }

  // Drag end
  const handleDragEnd = () => {
    setIsDragging(false)
    setDraggedIcon(null)
  }

  const handleDeleteDragOver = (e: React.DragEvent) => {
    e.preventDefault()
  }

  const handleDeleteDrop = (e: React.DragEvent) => {
    e.preventDefault()
    const icon = e.dataTransfer.getData('text/plain')
    if (icon && draggedIcon) {
      deleteShapeIcon(icon)
      setTipMessage(t('graphInput.deleteTip') as string)
    }
    setIsDragging(false)
    setDraggedIcon(null)
  }

  return (
    <div className="mt-3">
      <div className="font-bold text-sm font-fredokaOne flex items-center">
        {t('title.graphSelect')}
        <a
          className="ml-1 tooltip cursor-pointer before:w-32"
          aria-label={t('graphInput.titleTip') as string}
          data-tip={t('graphInput.titleTip')}
          href="https://lucide.dev/icons/"
          target="_blank"
          rel="noopener noreferrer"
        >
          <CircleQuestionMark size={16} />
        </a>
      </div>
      <div className="join w-full mt-2">
        <input
          type="text"
          aria-label={t('graphInput.graphInputTip') as string}
          placeholder={t('graphInput.graphInputTip') as string}
          className={`input input-bordered input-sm join-item flex-1 outline-none`}
          value={iconName}
          onChange={(e) => {
            setTipMessage('')
            setIconName(e.target.value)
          }}
          onKeyPress={handleKeyPress}
        />
        <button
          type="button"
          aria-label={t('graphInput.add') as string}
          className="btn btn-primary btn-sm join-item"
          onClick={validateAndLoadIcon}
        >
          {t('graphInput.add')}
        </button>
      </div>

      {/* operation tips */}
      {tipMessage && (
        <div className="flex items-center gap-x-1 mt-2">
          <Info size={16} />
          <span className="text-sm">{tipMessage}</span>
        </div>
      )}

      <div className="w-fit mt-2 bg-base-200 shadow-inner shadow-base-content/10 p-2 rounded-lg relative">
        <div className="flex flex-wrap w-64 gap-1 max-h-32 overflow-y-auto">
          {DEFAULT_SHAPE_ICON.map(({ type, iconName }) => {
            const IconComponent = DEFAULT_ICON_COMPONENTS[
              iconName as keyof typeof DEFAULT_ICON_COMPONENTS
            ]
            return (
              <button
                key={type}
                type="button"
                aria-label={`${t('title.shapeType')}: ${type}`}
                aria-pressed={currentShapeIcon === type}
                className={`flex items-center justify-center rounded-md border-0 bg-transparent p-1 cursor-pointer ${
                  currentShapeIcon === type ? 'bg-primary' : 'hover:bg-base-200'
                }`}
                onClick={() => {
                  updateCurrentShapeIcon(type)
                }}
              >
                <IconComponent
                  size={20}
                  color={currentShapeIcon === type ? '#fff' : 'currentColor'}
                />
              </button>
            )
          })}
          {shapeIconList.map((icon) => {
            const IconComponent = DEFAULT_ICON_COMPONENTS[icon] ?? lucideIcons?.[icon]
            return IconComponent ? (
              <button
                key={icon}
                type="button"
                aria-label={`${t('title.shapeType')}: ${icon}`}
                aria-pressed={currentShapeIcon === icon}
                draggable={currentShapeIcon !== icon}
                className={`flex items-center justify-center rounded-md border-0 bg-transparent p-1 cursor-pointer transition-opacity ${
                  currentShapeIcon === icon ? 'bg-primary' : 'hover:bg-base-200'
                } ${draggedIcon === icon ? 'opacity-50' : ''}`}
                onClick={() => {
                  updateCurrentShapeIcon(icon)
                }}
                onDragStart={(e) => handleDragStart(e, icon)}
                onDragEnd={handleDragEnd}
                onKeyDown={(event) => {
                  if (event.key === 'Delete' || event.key === 'Backspace') {
                    event.preventDefault()
                    deleteShapeIcon(icon)
                    setTipMessage(t('graphInput.deleteTip') as string)
                  }
                }}
              >
                <IconComponent
                  size={20}
                  color={currentShapeIcon === icon ? '#fff' : 'currentColor'}
                  className="pointer-events-none"
                />
              </button>
            ) : null
          })}
        </div>

        {/* delete area - only show when dragging */}
        {isDragging && (
          <div
            className="absolute bottom-2 right-2 w-7 h-7 bg-red-500 rounded-lg flex items-center justify-center shadow-lg animate-pulse transition-all duration-200 hover:bg-red-600 hover:scale-110"
            onDragOver={handleDeleteDragOver}
            onDrop={handleDeleteDrop}
          >
            <Trash2 size={16} color="#fff" />
          </div>
        )}
      </div>
    </div>
  )
}

export default ShapeSelectConfig
