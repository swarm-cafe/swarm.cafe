import { Icon } from './Icon'
import './Select.css'

export type Option = string | { value: string, label: string }
export interface OptionGroup { label: string, options: Option[] }

interface Props {
  /** what is chosen here. Nobody sees it, but it's read aloud */
  label: string
  options: (Option | OptionGroup)[]
  /** null: nothing is chosen yet */
  value: string | null
  /** what stands there until then */
  hint?: string
  disabled?: boolean
  onChange: (value: string) => void
}

const option = (one: Option) => typeof one === 'string' ? <option key={one} value={one}>{one}</option> : <option key={one.value} value={one.value}>{one.label}</option>

/** One of many. The browser shows them, so typing finds one. */
export function Select({ label, options, value, hint = '', disabled = false, onChange }: Props) {
  return (
    <span className="select">
      <select aria-label={label} value={value ?? ''} disabled={disabled} onChange={event => onChange(event.target.value)}>
        {value === null && <option value="" disabled>{hint}</option>}
        {options.map(one => typeof one === 'object' && 'options' in one ? <optgroup key={one.label} label={one.label}>{one.options.map(option)}</optgroup> : option(one))}
      </select>
      <Icon name="open" />
    </span>
  )
}
