// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

vi.mock('../../../../hooks/useVehicleCatalog', () => ({
  default: () => ({
    loading: false,
    vehicles: [
      { id: 1, category: 'motorcycle', categoryLabel: 'Motorcycle', brand: 'Honda', model: 'Click 125' },
      { id: 2, category: 'motorcycle', categoryLabel: 'Motorcycle', brand: 'Honda', model: 'Beat' },
    ],
  }),
}))

import VehicleFields from './VehicleFields'

function renderFields() {
  let form = { vehicle_type: '', vehicle_brand: '', vehicle_model: '' }
  const update = vi.fn(patch => { form = { ...form, ...patch }; rerender() })
  const view = render(<VehicleFields form={form} setForm={setter} />)
  function setter(fn) { update(fn(form)) }
  function rerender() { view.rerender(<VehicleFields form={form} setForm={setter} />) }
  return view
}

describe('enforcer issuance vehicle model', () => {
  it('selects a catalog model and supports a typed model not in the catalog', () => {
    const { container } = renderFields()
    fireEvent.change(container.querySelector('select'), { target: { value: 'Motorcycle' } })
    const brand = container.querySelectorAll('select')[1]
    fireEvent.change(brand, { target: { value: 'Honda' } })
    const model = screen.getByLabelText('Model')
    fireEvent.change(model, { target: { value: 'Click 125' } })
    expect(model.value).toBe('Click 125')

    fireEvent.change(model, { target: { value: '__other__' } })
    const typedModel = screen.getByPlaceholderText('Type the model')
    fireEvent.change(typedModel, { target: { value: 'Custom 150' } })
    expect(typedModel.value).toBe('Custom 150')
  })
})
