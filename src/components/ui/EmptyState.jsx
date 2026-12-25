import Button from './Button';

export default function EmptyState({
  icon: Icon,
  title = 'No records found',
  description = 'There are no items matching your criteria at this moment.',
  action = null,
  actionLabel,
  onAction,
  actionIcon: ActionIcon
}) {
  return (
    <div className="flex flex-col items-center justify-center p-8 text-center bg-white rounded-2xl border border-dashed border-slate-200">
      {Icon && (
        <div className="w-12 h-12 rounded-2xl bg-primary-50 flex items-center justify-center text-primary-600 mb-4 shadow-inner">
          <Icon className="h-6 w-6" aria-hidden="true" />
        </div>
      )}
      <h3 className="text-base font-semibold text-slate-900">{title}</h3>
      <p className="text-sm text-slate-500 max-w-sm mt-1 mb-5">{description}</p>
      {action ? (
        action
      ) : (
        actionLabel && onAction && (
          <Button onClick={onAction} icon={ActionIcon} variant="primary" size="sm">
            {actionLabel}
          </Button>
        )
      )}
    </div>
  );
}
