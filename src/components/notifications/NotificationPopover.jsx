import { useState, useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { Bell, FileText, CheckCircle2, Calendar, Award, Sparkles, ExternalLink, Wifi, WifiOff } from 'lucide-react';
import { useWebSocket } from '../../context/WebSocketContext';

export default function NotificationPopover() {
  const navigate = useNavigate();
  const [isOpen, setIsOpen] = useState(false);
  const popoverRef = useRef(null);

  const {
    notifications,
    unreadCount,
    markAsRead,
    markAllAsRead,
    isConnected,
  } = useWebSocket();

  // Handle outside click & escape key
  useEffect(() => {
    const handleClickOutside = (e) => {
      if (popoverRef.current && !popoverRef.current.contains(e.target)) {
        setIsOpen(false);
      }
    };
    const handleKeyDown = (e) => {
      if (e.key === 'Escape') {
        setIsOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('mousedown', handleClickOutside);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, []);

  const handleNotificationClick = async (n) => {
    markAsRead(n.id);
    if (n.link) {
      setIsOpen(false);
      navigate(n.link);
    }
  };

  const getIcon = (type) => {
    switch (type) {
      case 'application':
      case 'application_created':
      case 'application_status':
        return <FileText className="h-4 w-4 text-blue-600" />;
      case 'shortlist':
        return <CheckCircle2 className="h-4 w-4 text-emerald-600" />;
      case 'interview':
      case 'interview_invite':
      case 'interview_scheduled':
      case 'interview_evaluated':
        return <Calendar className="h-4 w-4 text-purple-600" />;
      case 'offer':
      case 'offer_issued':
      case 'offer_created':
      case 'offer_status':
        return <Award className="h-4 w-4 text-amber-600" />;
      default:
        return <Sparkles className="h-4 w-4 text-primary-600" />;
    }
  };

  const getTimeAgo = (dateStr) => {
    if (!dateStr) return 'Just now';
    const diff = Math.floor((new Date() - new Date(dateStr)) / 1000);
    if (diff < 60) return 'Just now';
    if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
    if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
    return `${Math.floor(diff / 86400)}d ago`;
  };

  return (
    <div className="relative inline-block" ref={popoverRef}>
      <button
        onClick={() => setIsOpen(!isOpen)}
        className={`p-2 rounded-xl relative transition-all duration-150 cursor-pointer ${
          isOpen
            ? 'bg-primary-100/80 text-primary-700 ring-2 ring-primary-200'
            : 'text-slate-500 hover:text-slate-800 hover:bg-slate-100'
        }`}
        title="Notifications"
        aria-label="Notifications"
        aria-expanded={isOpen}
      >
        <Bell className="h-5 w-5" />
        {unreadCount > 0 && (
          <span className="absolute top-1 right-1 flex h-2.5 w-2.5">
            <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-primary-400 opacity-75" />
            <span className="relative inline-flex rounded-full h-2.5 w-2.5 bg-primary-600 ring-2 ring-white" />
          </span>
        )}
      </button>

      {isOpen && (
        <div
          className="absolute right-0 sm:right-0 mt-3 w-80 sm:w-96 bg-white rounded-2xl shadow-2xl shadow-slate-900/15 border border-slate-200/90 z-50 overflow-hidden animate-in fade-in zoom-in-95 duration-150"
          style={{ transformOrigin: 'top right' }}
        >
          {/* Subtle Arrow Pointer pointing to Bell */}
          <div className="absolute -top-1.5 right-3.5 w-3 h-3 bg-slate-50 border-t border-l border-slate-200 rotate-45 z-10" />

          {/* Popover Header */}
          <div className="relative z-20 flex items-center justify-between px-4 py-3 bg-slate-50/90 border-b border-slate-100">
            <div className="flex items-center gap-2">
              <h4 className="text-sm font-bold text-slate-900 tracking-tight">Notifications</h4>
              {unreadCount > 0 ? (
                <span className="px-2 py-0.5 text-[10px] font-bold bg-primary-100 text-primary-700 rounded-full">
                  {unreadCount} new
                </span>
              ) : (
                <span className="px-2 py-0.5 text-[10px] font-semibold bg-slate-100 text-slate-500 rounded-full">
                  All caught up
                </span>
              )}
            </div>
            <div className="flex items-center gap-3">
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
                  onClick={markAllAsRead}
                  className="text-[11px] font-semibold text-primary-600 hover:text-primary-800 transition-colors cursor-pointer"
                >
                  Mark all read
                </button>
              )}
            </div>
          </div>

          {/* Notifications List */}
          <div className="divide-y divide-slate-100 max-h-80 overflow-y-auto">
            {notifications.length === 0 ? (
              <div className="p-8 text-center text-slate-400 text-xs space-y-1">
                <Bell className="h-6 w-6 mx-auto text-slate-300 stroke-[1.5]" />
                <p className="font-semibold text-slate-600">No notifications right now</p>
                <p className="text-[11px] text-slate-400">Updates about applications, interviews & offers will appear here live.</p>
              </div>
            ) : (
              notifications.map((n) => {
                const isUnread = !n.isRead && !n.read && !n.is_read;
                return (
                  <div
                    key={n.id}
                    onClick={() => handleNotificationClick(n)}
                    className={`p-3.5 hover:bg-slate-50/90 transition-colors cursor-pointer flex items-start gap-3 relative ${
                      isUnread ? 'bg-primary-50/50' : 'bg-white'
                    }`}
                  >
                    {isUnread && (
                      <span className="absolute left-1.5 top-1/2 -translate-y-1/2 w-1.5 h-6 bg-primary-500 rounded-full" />
                    )}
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
                        <span className="inline-flex items-center gap-1 mt-1 text-[10px] font-semibold text-primary-600 hover:text-primary-700">
                          View details <ExternalLink className="h-2.5 w-2.5" />
                        </span>
                      )}
                    </div>
                  </div>
                );
              })
            )}
          </div>

          {/* Popover Footer */}
          <div className="py-2.5 px-4 bg-slate-50/70 border-t border-slate-100 flex items-center justify-between text-[10px] text-slate-400 font-medium">
            <span>HiringWala Live Notifications</span>
            <span className="flex items-center gap-1 text-emerald-600">
              <Wifi className="h-3 w-3" />
              Real-time Active
            </span>
          </div>
        </div>
      )}
    </div>
  );
}
