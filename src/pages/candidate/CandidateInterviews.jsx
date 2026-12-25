import { useState, useEffect, useCallback, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { apiFetch } from '../../config/api';
import { formatDateTime } from '../../utils/helpers';
import {
  Calendar, Clock, Video, Code2, Users, Building2,
  RefreshCw, AlertCircle
} from 'lucide-react';
import Header from '../../components/layout/Header';
import Card from '../../components/ui/Card';
import Badge from '../../components/ui/Badge';
import Button from '../../components/ui/Button';
import EmptyState from '../../components/ui/EmptyState';

export default function CandidateInterviews() {
  const { firebaseUser } = useAuth();
  const navigate = useNavigate();

  const [interviews, setInterviews] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const mountedRef = useRef(true);
  const loadSeqRef = useRef(0);

  const loadInterviews = useCallback(async () => {
    const seq = ++loadSeqRef.current;
    setLoading(true);
    setError('');

    try {
      const data = await apiFetch('/api/interviews/candidate', {}, firebaseUser);
      if (!mountedRef.current || seq !== loadSeqRef.current) return;
      if (data && data.success && Array.isArray(data.data)) {
        setInterviews(data.data);
      } else {
        setInterviews([]);
      }
    } catch (err) {
      if (!mountedRef.current || seq !== loadSeqRef.current) return;
      setError(err.message || 'Failed to load your interview rounds.');
    } finally {
      if (mountedRef.current && seq === loadSeqRef.current) {
        setLoading(false);
      }
    }
  }, [firebaseUser]);

  useEffect(() => {
    mountedRef.current = true;
    loadInterviews();
    return () => {
      mountedRef.current = false;
    };
  }, [loadInterviews]);

  return (
    <div className="space-y-6">
      <Header
        title="My Interview Rounds & Schedule"
        subtitle="Track your scheduled Technical and HR / Managerial interview rounds and join video calls"
        showSearch={false}
        showNotifications={false}
      />

      {/* Loading State */}
      {loading && (
        <div className="flex flex-col items-center justify-center py-20 bg-white rounded-2xl border border-slate-200">
          <RefreshCw className="h-8 w-8 animate-spin text-primary-500 mb-3" />
          <p className="text-sm font-semibold text-slate-700">Loading your interview rounds…</p>
        </div>
      )}

      {/* Error State */}
      {!loading && error && (
        <div role="alert" className="p-8 bg-red-50 border border-red-200 rounded-2xl text-center space-y-3 max-w-md mx-auto my-6">
          <AlertCircle className="h-8 w-8 text-red-500 mx-auto" aria-hidden="true" />
          <h3 className="font-bold text-red-900 text-sm">Error Loading Interviews</h3>
          <p className="text-xs text-red-700">{error}</p>
          <Button type="button" size="sm" variant="outline" icon={RefreshCw} onClick={loadInterviews}>
            Try Again
          </Button>
        </div>
      )}

      {/* Data List or Empty State */}
      {!loading && !error && (
        interviews.length === 0 ? (
          <EmptyState
            icon={Calendar}
            title="No interview rounds scheduled yet"
            description="Submit your job applications and resume to get shortlisted for technical and HR interviews with hiring companies."
            actionLabel="Explore Open Jobs"
            onAction={() => navigate('/candidate/jobs')}
          />
        ) : (
          <div className="space-y-4">
            {interviews.map((item) => {
              const interviewId = item.id || item.interview_id;
              const isCompleted = item.status === 'completed' || item.interview_status === 'completed';
              const dateStr = item.scheduled_at ? formatDateTime(item.scheduled_at) : 'Pending';

              return (
                <Card
                  key={interviewId}
                  padding="lg"
                  className={`transition-all border ${
                    isCompleted
                      ? 'border-emerald-200 bg-emerald-50/10'
                      : 'border-slate-200 hover:border-slate-300'
                  }`}
                >
                  <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-6">
                    {/* Left Info */}
                    <div className="space-y-2 min-w-0 max-w-xl">
                      <div className="flex items-center gap-2 flex-wrap">
                        <h3 className="font-bold text-slate-900 text-base">{item.job_title}</h3>
                        <Badge
                          variant={item.round_type === 'hr_managerial' ? 'purple' : 'indigo'}
                          size="sm"
                          icon={item.round_type === 'hr_managerial' ? Users : Code2}
                        >
                          {item.round_type === 'hr_managerial' ? 'HR / Managerial Round' : 'Technical Round'}
                        </Badge>
                      </div>

                      <p className="text-xs text-slate-600 font-semibold">{item.round_name}</p>

                      <p className="text-xs text-slate-500 flex items-center gap-1.5 flex-wrap">
                        <Building2 className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                        <span>{item.company_name}</span>
                        <span>•</span>
                        <span>Interviewer: <strong>{item.interviewer_name || 'Hiring Manager'}</strong></span>
                      </p>

                      <div className="flex flex-wrap items-center gap-3 text-xs text-slate-600 pt-1">
                        <span className="inline-flex items-center gap-1.5 font-mono">
                          <Clock className="w-3.5 h-3.5 text-primary-500 shrink-0" />
                          {dateStr}
                        </span>
                        {item.duration_minutes && (
                          <span className="px-2 py-0.5 rounded-full bg-slate-100 text-slate-600 text-[11px] font-semibold">
                            {item.duration_minutes} min
                          </span>
                        )}
                      </div>

                      {(item.notes || item.location_or_notes) && (
                        <p className="text-xs text-slate-500 bg-slate-50 border border-slate-100 rounded-xl px-3 py-2">
                          {item.notes || item.location_or_notes}
                        </p>
                      )}
                    </div>

                    {/* Status & Join Button */}
                    <div className="flex flex-col lg:items-end gap-3 shrink-0">
                      <Badge variant={isCompleted ? 'success' : 'teal'} size="md">
                        {isCompleted ? 'Round Completed' : 'Scheduled & Confirmed'}
                      </Badge>

                      {item.meeting_link && !isCompleted && (
                        <a
                          href={item.meeting_link}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-primary-600 text-white text-xs font-bold hover:bg-primary-700 transition-colors shadow-md shadow-primary-600/20"
                        >
                          <Video className="w-4 h-4" /> Join Video Interview
                        </a>
                      )}
                    </div>
                  </div>
                </Card>
              );
            })}
          </div>
        )
      )}
    </div>
  );
}
