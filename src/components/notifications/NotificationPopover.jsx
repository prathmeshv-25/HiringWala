import { useState, useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Bell,
  FileText,
  CheckCircle2,
  Calendar,
  Award,
  Sparkles,
  ExternalLink,
  Wifi,
  WifiOff,
  Eye,
  Shield,
  Users,
  Briefcase,
  Trash2,
  RefreshCw,
  AlertCircle,
} from 'lucide-react';
import { useWebSocket } from '../../context/WebSocketContext';

export default function NotificationPopover() {
  const navigate = useNavigate();
  const [isOpen, setIsOpen] = useState(false);
  const popoverRef = useRef(null);
  const triggerRef = useRef(null);

  const {
    notifications,
    unreadCount,
    notificationsTotal,
    notificationsLoading,
    notificationsError,
    markAsRead,
    markAllAsRead,
    clearReadNotifications,
    deleteNotification,
    loadMoreNotifications,
    refreshNotifications,
    isConnected,
  } = useWebSocket();

  // Handle outside click, Escape key, and focus restoration
  useEffect(() => {
    const handleClickOutside = (e) => {
      if (popoverRef.current && !popoverRef.current.contains(e.target)) {
        setIsOpen(false);
      }
    };
    const handleKeyDown = (e) => {
      if (e.key === 'Escape' && isOpen) {
        e.preventDefault();
        setIsOpen(false);
        triggerRef.current?.focus();
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('mousedown', handleClickOutside);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [isOpen]);

  const handleNotificationClick = async (n) => {
    const isUnread = !n.isRead && !n.read && !n.is_read;
    if (isUnread) {
      await markAsRead(n.id);
    }
    if (n.link) {
      setIsOpen(false);
      navigate(n.link);
    }
  };

  const getIcon = (type) => {
    switch (type) {
      case 'application_viewed':
        return <Eye className="h-4 w-4 text-purple-600" aria-hidden="true" />;
      case 'application':
      case 'new_application':
      case 'application_created':
      case 'application_status':
        return <FileText className="h-4 w-4 text-blue-600" aria-hidden="true" />;
      case 'shortlist':
      case 'shortlist_update':
        return <CheckCircle2 className="h-4 w-4 text-emerald-600" aria-hidden="true" />;
      case 'screening_complete':
        return <Sparkles className="h-4 w-4 text-teal-600" aria-hidden="true" />;
      case 'interview':
      case 'interview_invite':
      case 'interview_scheduled':
      case 'interview_evaluated':
      case 'reminder':
        return <Calendar className="h-4 w-4 text-purple-600" aria-hidden="true" />;
      case 'offer':
      case 'offer_issued':
      case 'offer_created':
      case 'offer_status':
        return <Award className="h-4 w-4 text-amber-600" aria-hidden="true" />;
      case 'team_activity':
        return <Users className="h-4 w-4 text-indigo-600" aria-hidden="true" />;
      case 'job_recommendation':
        return <Briefcase className="h-4 w-4 text-primary-600" aria-hidden="true" />;
      case 'account_security':
        return <Shield className="h-4 w-4 text-slate-700" aria-hidden="true" />;
      default:
        return <Sparkles className="h-4 w-4 text-primary-600" aria-hidden="true" />;
    }
  };

  const getTimeAgo = (dateStr) => {
    if (!dateStr) return 'Just now';
    const parsed = new Date(dateStr);
    if (Number.isNaN(parsed.getTime())) return 'Recently';
    const diff = Math.floor((Date.now() - parsed.getTime()) / 1000);
    if (diff < 60) return 'Just now';
    if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
    if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
    return `${Math.floor(diff / 86400)}d ago`;
  };

  const hasReadNotifications = notifications.some((n) => n.isRead || n.read || n.is_read);
  const hasMore = notificationsTotal > notifications.length;

  return (
    <div className="relative inline-block" ref={popoverRef}>
      <button
        ref={triggerRef}
        type="button"
        onClick={() => setIsOpen((prev) => !prev)}
        className={`p-2 rounded-xl relative transition-all duration-150 cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 ${
          isOpen
            ? 'bg-primary-100/80 text-primary-700 ring-2 ring-primary-200'
            : 'text-slate-500 hover:text-slate-800 hover:bg-slate-100'
        }`}
        title={unreadCount > 0 ? `${unreadCount} unread notifications` : 'Notifications'}
        aria-label={unreadCount > 0 ? `Notifications (${unreadCount} unread)` : 'Notifications'}
        aria-haspopup="dialog"
        aria-expanded={isOpen}
      >
        <Bell className="h-5 w-5" aria-hidden="true" />
        {unreadCount > 0 && (
          <span className="absolute -top-0.5 -right-0.5 min-w-[18px] h-[18px] px-1 flex items-center justify-center rounded-full bg-primary-600 text-white text-[10px] font-bold leading-none ring-2 ring-white">
            {unreadCount > 99 ? '99+' : unreadCount}
          </span>
        )}
      </button>

      {isOpen && (
        <div
          role="dialog"
          aria-label="Notifications"
          className="fixed inset-x-3 top-16 sm:inset-auto sm:absolute sm:right-0 sm:top-full sm:mt-3 sm:w-96 bg-white rounded-2xl shadow-2xl shadow-slate-900/15 border border-slate-200/90 z-50 overflow-hidden animate-fade-in"
        >
          {/* Subtle Arrow Pointer pointing to Bell on desktop */}
          <div className="hidden sm:block absolute -top-1.5 right-3.5 w-3 h-3 bg-slate-50 border-t border-l border-slate-200 rotate-45 z-10" aria-hidden="true" />

          {/* Popover Header */}
          <div className="relative z-20 flex items-center justify-between px-4 py-3 bg-slate-50/95 border-b border-slate-100 gap-2">
            <div className="flex items-center gap-2 min-w-0">
              <h4 className="text-sm font-bold text-slate-900 tracking-tight">Notifications</h4>
              {unreadCount > 0 ? (
                <span className="px-2 py-0.5 text-[10px] font-bold bg-primary-100 text-primary-700 rounded-full shrink-0">
                  {unreadCount} new
                </span>
              ) : (
                <span className="px-2 py-0.5 text-[10px] font-semibold bg-slate-100 text-slate-500 rounded-full shrink-0">
                  All caught up
                </span>
              )}
            </div>
            <div className="flex items-center gap-2.5 shrink-0">
              <div className="flex items-center gap-1.5 text-[10px] font-medium text-slate-500">
                <span
                  className={`inline-block w-2 h-2 rounded-full ${
                    isConnected ? 'bg-emerald-500 shadow-xs shadow-emerald-500/50 animate-pulse' : 'bg-amber-400'
                  }`}
                />
                <span className="hidden sm:inline">{isConnected ? 'Live' : 'Syncing'}</span>
              </div>
              {unreadCount > 0 && (
                <button
                  type="button"
                  onClick={markAllAsRead}
                  className="text-[11px] font-semibold text-primary-600 hover:text-primary-800 transition-colors cursor-pointer"
                >
                  Mark all read
                </button>
              )}
              {hasReadNotifications && (
                <button
                  type="button"
                  onClick={clearReadNotifications}
                  className="text-[11px] font-semibold text-slate-500 hover:text-red-600 transition-colors cursor-pointer"
                >
                  Clear read
                </button>
              )}
            </div>
          </div>

          {/* Notifications List */}
          <div className="divide-y divide-slate-100 max-h-80 overflow-y-auto">
            {notificationsLoading && notifications.length === 0 ? (
              <div className="p-4 space-y-3" role="status" aria-label="Loading notifications">
                {[1, 2, 3].map((item) => (
                  <div key={item} className="h-14 rounded-xl animate-shimmer" />
                ))}
              </div>
            ) : notificationsError && notifications.length === 0 ? (
              <div className="p-6 text-center space-y-2" role="alert">
                <AlertCircle className="h-6 w-6 mx-auto text-red-500" aria-hidden="true" />
                <p className="text-xs font-semibold text-slate-700">{notificationsError}</p>
                <button
                  type="button"
                  onClick={refreshNotifications}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-slate-100 hover:bg-slate-200 text-slate-700 cursor-pointer"
                >
                  <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                  Retry
                </button>
              </div>
            ) : notifications.length === 0 ? (
              <div className="p-8 text-center text-slate-400 text-xs space-y-1">
                <Bell className="h-6 w-6 mx-auto text-slate-300 stroke-[1.5]" aria-hidden="true" />
                <p className="font-semibold text-slate-600">No notifications right now</p>
                <p className="text-[11px] text-slate-400">Updates about applications, interviews & offers will appear here live.</p>
              </div>
            ) : (
              <>
                {notificationsError && (
                  <div role="alert" className="px-4 py-2.5 bg-red-50 border-b border-red-100 flex items-center justify-between gap-2 text-xs text-red-700">
                    <div className="flex items-center gap-2 min-w-0">
                      <AlertCircle className="h-3.5 w-3.5 text-red-500 shrink-0" aria-hidden="true" />
                      <span className="font-medium truncate">{notificationsError}</span>
                    </div>
                    <button
                      type="button"
                      onClick={() => refreshNotifications()}
                      className="text-[11px] font-semibold text-red-700 hover:text-red-900 underline shrink-0 cursor-pointer"
                    >
                      Refresh
                    </button>
                  </div>
                )}
                {notifications.map((n) => {
                  const isUnread = !n.isRead && !n.read && !n.is_read;
                  return (
                    <div
                      key={n.id}
                      className={`group flex items-stretch relative transition-colors hover:bg-slate-50/90 ${
                        isUnread ? 'bg-primary-50/50' : 'bg-white'
                      }`}
                    >
                      {isUnread && (
                        <span className="absolute left-1.5 top-1/2 -translate-y-1/2 w-1.5 h-6 bg-primary-500 rounded-full" aria-hidden="true" />
                      )}
                      <button
                        type="button"
                        onClick={() => handleNotificationClick(n)}
                        className="flex-1 text-left p-3.5 pl-4 flex items-start gap-3 min-w-0 cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-primary-500"
                      >
                        <div className="p-2 rounded-xl bg-slate-100 shrink-0 mt-0.5 shadow-2xs">
                          {getIcon(n.type)}
                        </div>
                        <div className="flex-1 min-w-0">
                          <div className="flex items-center justify-between gap-2">
                            <p className={`text-xs truncate ${isUnread ? 'font-bold text-slate-900' : 'font-semibold text-slate-700'}`}>
                              {n.title}
                            </p>
                            <span className="text-[10px] text-slate-400 shrink-0 font-medium">
                              {getTimeAgo(n.createdAt || n.created_at)}
                            </span>
                          </div>
                          <p className="text-xs text-slate-600 mt-0.5 line-clamp-2 leading-relaxed">
                            {n.message}
                          </p>
                          {n.link && (
                            <span className="inline-flex items-center gap-1 mt-1 text-[10px] font-semibold text-primary-600">
                              View details <ExternalLink className="h-2.5 w-2.5" aria-hidden="true" />
                            </span>
                          )}
                        </div>
                      </button>
                      <button
                        type="button"
                        onClick={() => deleteNotification(n.id)}
                        aria-label={`Delete notification: ${n.title}`}
                        title="Delete notification"
                        className="px-2.5 text-slate-300 hover:text-red-600 opacity-100 sm:opacity-0 sm:group-hover:opacity-100 focus:opacity-100 transition-opacity cursor-pointer"
                      >
                        <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                      </button>
                    </div>
                  );
                })}
                {hasMore && (
                  <div className="p-2.5 text-center bg-slate-50/50">
                    <button
                      type="button"
                      onClick={loadMoreNotifications}
                      disabled={notificationsLoading}
                      className="text-xs font-semibold text-primary-600 hover:text-primary-800 cursor-pointer disabled:opacity-50"
                    >
                      {notificationsLoading ? 'Loading…' : `Load older notifications (${notificationsTotal - notifications.length} remaining)`}
                    </button>
                  </div>
                )}
              </>
            )}
          </div>

          {/* Popover Footer */}
          <div className="py-2.5 px-4 bg-slate-50/70 border-t border-slate-100 flex items-center justify-between text-[10px] text-slate-500 font-medium">
            <span>HiringWala Notifications</span>
            {isConnected ? (
              <span className="flex items-center gap-1 text-emerald-600">
                <Wifi className="h-3 w-3" aria-hidden="true" />
                Real-time active
              </span>
            ) : (
              <span className="flex items-center gap-1 text-amber-600">
                <WifiOff className="h-3 w-3" aria-hidden="true" />
                Reconnecting live sync…
              </span>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
