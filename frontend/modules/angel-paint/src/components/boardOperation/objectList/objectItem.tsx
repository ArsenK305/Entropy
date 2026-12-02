import { FC } from 'react'
import { useTranslation } from 'react-i18next'
import { Eye, EyeOff, GripVertical } from 'lucide-react'
import { ObjectListRow } from '@/core/element/layer/objectList'

interface IProps {
  row: ObjectListRow
  onSelect: () => void
  onToggleVisible: () => void
}

const ObjectItem: FC<IProps> = ({ row, onSelect, onToggleVisible }) => {
  const { t } = useTranslation()
  const iconColor = row.selected ? '#fff' : '#66CC8A'
  const rowLabel = t(row.labelKey)

  return (
    <li
      className={`flex items-center justify-between flex-row my-1 px-2 rounded-lg overflow-hidden group h-12 transition-all duration-200 ${
        row.selected ? 'bg-primary' : ''
      } ${row.visible ? '' : 'opacity-50'}`}
    >
      <button
        type="button"
        className={`min-w-0 flex-1 truncate border-0 bg-transparent text-left ${
          row.selected ? 'text-white font-semibold' : 'hover:bg-slate-100'
        }`}
        aria-pressed={row.selected}
        onClick={onSelect}
      >
        {rowLabel}
        {row.detail ? (
          <span className={row.selected ? 'font-normal' : 'text-slate-500'}>
            {` ${row.detail}`}
          </span>
        ) : null}
      </button>
      <span className="ml-2 flex items-center gap-x-2 shrink-0">
        <button
          type="button"
          className="border-0 bg-transparent p-1"
          aria-label={`${rowLabel}: ${t(row.visible ? 'objectList.hide' : 'objectList.show')}`}
          aria-pressed={!row.visible}
          onClick={onToggleVisible}
        >
          {row.visible ? (
            <Eye color={iconColor} size={16} />
          ) : (
            <EyeOff color={iconColor} size={16} />
          )}
        </button>
        <GripVertical
          className="drag-object-list-handle hidden group-hover:block xs:block cursor-grab"
          color={iconColor}
          size={16}
          aria-hidden="true"
        />
      </span>
    </li>
  )
}

export default ObjectItem
