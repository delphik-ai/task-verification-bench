#' @name ars
#' 
#' @title Code to implement Adaptive Rejection Sampling (ARS) function
#' 
#' @description
#' This function will perform Adaptive Rejection Sampling
#' 
#' @usage ars(density_function, domain, sample_count = 1)
#' 
#' @param density_function The vectorized density function
#' @param domain A vector of lower and upper domain bounds
#' @param sample_count Number of sample points to generate.
#' 
#' @return sample A vector of n elements, each element being a sample from g
#' 
#' @author 
#' Steven Chang \email{stchang22@berkeley.edu}; Willy Lai \email{sv3323@berkeley.edu}; 
#' Jason Poulos \email{poulos@berkeley.edu}; Shengying Wang \email{swang10@berkeley.edu}
#' 
#' @references
#' Gilks, W.R., P. Wild. (1992) Adaptive Rejection Sampling for Gibbs Sampling, Applied Statistics
#' 41:337–348.
#' 
#' @examples
#' g <- function(x) dnorm(x)
#' D <- c(-Inf, Inf)
#' ars(g, D, 10)

ars_core <- function(g, D, n = 1, a = NA, b = NA) {
  if (!is.function(g)) stop("density_function must be a function")
  if (!is.numeric(D) || length(D) != 2 || anyNA(D) || D[1] >= D[2])
    stop("domain must contain increasing numeric bounds")
  if (!is.numeric(n) || length(n) != 1 || is.na(n) || !is.finite(n) ||
      n <= 0 || n != floor(n))
    stop("sample count must be a positive integer")
  # A grid detects a clear violation before constructing the tangent hull.
  if (all(is.finite(D))) {
    limits <- D
  } else {
    probe <- numeric()
    probe_values <- numeric()
    step <- 16
    searches <- list(c(16384, 16), c(16384, 1),
                     c(16384, 0.1), c(16384, 0.01),
                     c(65536, 16), c(65536, 1),
                     c(262144, 16), c(262144, 1),
                     c(1048576, 16), c(1048576, 1))
    for (search in searches) {
      radius <- search[1]
      step <- search[2]
      probe <- seq(-radius, radius, by = step)
      probe <- probe[probe >= D[1] & probe <= D[2]]
      probe_values <- suppressWarnings(g(probe))
      if (any(is.finite(probe_values) & probe_values > 0)) break
    }
    if (!is.numeric(probe_values) || length(probe_values) != length(probe) ||
        !any(is.finite(probe_values) & probe_values > 0))
      stop("density has insufficient positive support in the search region")
    center <- probe[which.max(probe_values)]
    reach <- min(16, 8 * step)
    limits <- c(if (is.finite(D[1])) D[1] else center - reach,
                if (is.finite(D[2])) D[2] else center + reach)
  }
  if (limits[1] >= limits[2]) stop("invalid inspection interval")
  grid <- seq(limits[1], limits[2], length.out = 201)
  values <- g(grid)
  if (all(is.finite(D)) && !any(is.finite(values) & values > 0)) {
    # A narrow mode need not coincide with the coarse grid. Search the
    # supplied finite interval before choosing a local refinement center.
    for (count in c(1001, 10001, 100001, 1000001)) {
      grid <- seq(D[1], D[2], length.out = count)
      values <- g(grid)
      if (any(is.finite(values) & values > 0)) break
    }
    if (!any(is.finite(values) & values > 0))
      stop("density has insufficient positive support in the domain")
    peak <- which.max(replace(values, !is.finite(values), -Inf))
    span <- max((D[2] - D[1]) / 100, 8 * (D[2] - D[1]) / (length(grid) - 1))
    limits <- c(max(D[1], grid[peak] - span),
                min(D[2], grid[peak] + span))
    grid <- seq(limits[1], limits[2], length.out = 201)
    values <- g(grid)
  }
  # A narrow log-concave density can underflow at every coarse grid point
  # except its mode. Refine the inspection interval until it is resolved.
  for (refinement in seq_len(12)) {
    if (sum(is.finite(values) & values > 0) >= 3) break
    center <- grid[which.max(replace(values, !is.finite(values), -Inf))]
    reach <- (limits[2] - limits[1]) / 20
    limits <- c(max(D[1], center - reach), min(D[2], center + reach))
    grid <- seq(limits[1], limits[2], length.out = 201)
    values <- g(grid)
  }
  if (!is.numeric(values) || length(values) != length(grid) ||
      anyNA(values) || any(values < 0))
    stop("density must return nonnegative finite vectorized values")
  positive <- which(is.finite(values) & values > 0)
  if (length(positive) < 3) stop("density has insufficient positive support")
  if (any(values[min(positive):max(positive)] <= 0))
    stop("Density is not log-concave: disconnected positive support")
  support_D <- D
  if (!is.finite(D[1]) && min(positive) > 1)
    support_D[1] <- grid[min(positive) - 1]
  if (!is.finite(D[2]) && max(positive) < length(grid))
    support_D[2] <- grid[max(positive) + 1]
  log_values <- log(values[positive])
  slopes <- diff(log_values) / diff(grid[positive])
  if (any(diff(slopes) > 1e-5)) stop("density is not log-concave")
  # A constant or exponential log density has a linear tangent hull.
  # Draw directly from that exact hull to avoid division by a zero slope.
  rate <- (log_values[length(log_values)] - log_values[1]) /
          (grid[positive[length(positive)]] - grid[positive[1]])
  linear_log <- log_values[1] + rate * (grid[positive] - grid[positive[1]])
  if (all(is.finite(D)) && all(values > 0) && length(slopes) > 0 &&
      max(abs(log_values - linear_log)) < 1e-7) {
    u <- runif(n)
    span <- rate * (D[2] - D[1])
    if (abs(span) < 1e-8) return(runif(n, D[1], D[2]))
    if (span > 40)
      return(D[2] + log(u + (1 - u) * exp(-span)) / rate)
    return(D[1] + log1p(u * expm1(span)) / rate)
  }

  h = function(x) log(g(x))
  samp = numeric(n)
  if ((is.na(a) + is.na(b)) == 1) {
    stop('Please either specify both a and b, or do not specify both')
  }
  auto_start <- is.na(a) && is.na(b)
  if (auto_start) {
    peak <- which.max(values)
    left_index <- max(min(positive), peak - 8)
    right_index <- min(max(positive), peak + 8)
    if (left_index >= right_index)
      stop("density has insufficient positive support near its mode")
    a <- grid[left_index]
    b <- grid[right_index]
  }
  T_k = if (auto_start) c(a, b) else startingpoints(D,h,a,b)
  if (T_k[1] < D[1] | T_k[2] > D[2]) {
    stop("At least one of the starting points is outside the domain.")
  }
  if (g(T_k[1]) <= 0 | g(T_k[2]) <=0) {
    stop("Invalid starting points")
  }
  Low = createLowHull(T_k,h,D)
  Up = createUpHull(T_k,h,support_D)
  k = 0
  while(k < n) {
    x.star = sampleUp(Up)
    proposal_density = g(x.star)
    if (!is.numeric(proposal_density) || length(proposal_density) != 1 ||
        is.na(proposal_density) || !is.finite(proposal_density) ||
        proposal_density < 0)
      stop("density must return a finite nonnegative value")
    if (proposal_density == 0) {
      if (x.star > min(T_k) && x.star < max(T_k))
        stop("Density is not log-concave: zero inside positive support")
      # A zero-density proposal outside connected support is an ordinary
      # rejection, not evidence that the positive density is non-concave.
      next
    }
    u = runif(1)
    evals = evalSampPt(x.star,Up,Low)
    testforreject = rejectiontest(x.star,u,evals[1],evals[2],h)
    A = testforreject[1]
    Ups = testforreject[2]
    islogconcave = testforreject[3]
    if (!islogconcave) stop("Density is not log-concave at sampled point")
    if (A) {
      k = k + 1
      samp[k] = x.star 
      
      if (Ups) {
        T_k = sort(c(T_k,x.star))
      }
    } else {
      T_k = sort(c(T_k,x.star))
      Up = try(createUpHull(T_k,h,support_D),silent = TRUE)
      if (inherits(Up, "try-error")) {
        stop('We may have sampled a number that is too large or too small.\n Please adjust either the starting points or
             the domain.')
      }
      Low = createLowHull(T_k,h,D)
    }
    
  }
  
  return(samp)
}

## startingpoints ##
# This function will decide the starting points of the 
# Adaptive Rejection Sampling function.
## Inputs: 'D' is an interval specifying the lower and upper bounds of the target density 
##         'h' is the log of the target density
## Output: 'T' is a row vector of two elements

h_deriv <- function(h, x) {
  step <- pmax(1e-5, abs(x) * 1e-5)
  center <- h(x)
  left <- suppressWarnings(h(x - step))
  right <- suppressWarnings(h(x + step))
  result <- (right - left) / (2 * step)
  forward <- !is.finite(left) & is.finite(right)
  backward <- is.finite(left) & !is.finite(right)
  result[forward] <- (right[forward] - center[forward]) / step[forward]
  result[backward] <- (center[backward] - left[backward]) / step[backward]
  result
}

startingpoints <- function(D,h,A,B){
  #When the user doesn't specify the domain, the input argument could be NA's.
  D[1][which(is.na(D[1])==TRUE)] <- -Inf #turn NA to Infinity
  D[2][which(is.na(D[2])==TRUE)] <- Inf
  if (D[1]==-Inf && D[2]==Inf){
    if (is.numeric(A) & is.numeric(B)) {
      a <- A
      b <- B
    } else {
      # Locate a reasonable initial bracket for shifted log-concave
      # densities rather than assuming the mode is near zero.
      probe <- numeric()
      log_probe <- numeric()
      step <- 16
      for (step in c(16, 1, 0.1, 0.01)) {
        probe <- seq(-16384, 16384, by = step)
        log_probe <- suppressWarnings(h(probe))
        if (any(is.finite(log_probe))) break
      }
      if (all(!is.finite(log_probe))) stop("No finite density near the search region")
      coarse <- probe[which.max(log_probe)]
      local <- seq(coarse - step, coarse + step, length.out = 129)
      mode <- local[which.max(suppressWarnings(h(local)))]
      radius <- min(4, step / 2)
      for (attempt in seq_len(20)) {
        if (all(is.finite(h(c(mode - radius, mode + radius))))) break
        radius <- radius / 2
      }
      a <- mode - radius
      b <- mode + radius
    }
    ap = h_deriv(h, a)
    bp = h_deriv(h, b)
    #  return(c(ap,bp)) 
    if (ap > 0 & bp < 0){  #check whether we have an optim between a and b
      T <- c(a,b)   #assign a and b as a row vector
    } else if (ap > 0 & bp >= 0){
      stop("No points to the right of the mode")
    } else if (ap <= 0 & bp < 0) {
      stop("No points to the left of the mode")
    }
    else {
      stop("Please give a valid domain for g(x)!\nPlease try again!")
    }
  }
  else if (D[1]==-Inf){
    offset <- 0.003
    for (attempt in seq_len(20)) {
      b <- D[2] - offset
      if (is.finite(h(b))) break
      offset <- offset / 2
    }
    a <- min(-4, b - 4)
    for (attempt in seq_len(20)) {
      if (is.finite(h(a))) break
      a <- (a + b) / 2
    }
    if (!is.finite(h(a)) || !is.finite(h(b)) ||
        h_deriv(h, a) <= 0) {
      probe <- seq(-16384, min(D[2], 16384), by = 1)
      values <- suppressWarnings(h(probe))
      if (all(!is.finite(values))) stop("No finite density in search region")
      mode <- probe[which.max(values)]
      a <- mode - 4
      b <- min(D[2] - 0.003, mode + 4)
    }
    T <- c(a,b)
  }
  else if (D[2]==Inf){
    if (is.numeric(A)) {
      a <- A
    } else {
      a <- D[1] + 0.003
    }
    if (is.numeric(B)) {
      b = B
    } else {
      b = 4
    }
    if (a >= b) b <- a + 4
    for (attempt in seq_len(20)) {
      if (is.finite(h(b))) break
      b <- (a + b) / 2
    }
    if (!is.finite(h(a)) || !is.finite(h(b)) ||
        h_deriv(h, b) >= 0) {
      probe <- seq(max(D[1], -16384), 16384, by = 1)
      values <- suppressWarnings(h(probe))
      if (all(!is.finite(values))) stop("No finite density in search region")
      mode <- probe[which.max(values)]
      a <- max(D[1] + 0.003, mode - 4)
      b <- mode + 4
    }
    T <- c(a,b)
  }
  else {
    if (is.numeric(A) & is.numeric(B)) {
      a = A
      b = B
    } else {
      inset <- min(0.003, (D[2] - D[1]) / 4)
      a <- D[1] + inset
      b <- D[2] - inset
      if (!is.finite(h(a)) || !is.finite(h(b))) {
        probe <- seq(D[1], D[2], length.out = 201)
        finite <- which(is.finite(suppressWarnings(h(probe))))
        if (length(finite) < 3) stop("No finite density in domain")
        center <- finite[which.max(h(probe[finite]))]
        left <- finite[finite < center]
        right <- finite[finite > center]
        if (!length(left) || !length(right)) stop("No interior mode in domain")
        a <- probe[left[max(1, length(left) - 7)]]
        b <- probe[right[min(8, length(right))]]
      }
    }
    T <- c(a,b)
  }
  
  return(T)
}

## createLowHull ##
# This function will return the necessary information to find the line segments that
# make up the lower boundary.
## Inputs: 'T' is the set/vector of abscissae
##         'h' is the log of the target density
##         'D' is the vector that specifies the domain
## Output: a dataframe with the following information
##         'm' is the vector of slopes of the line segments between two intersection points
##         'b' is the vector of y-intercepts of the line segments
##         'left' is the vector of left starting points of each line segment
##         'right' is the vector of right ending points of each line segment

createLowHull = function(T, h, D) {
  
  m = (h(T[-1]) - h(T[-length(T)]))/(T[-1] - T[-length(T)])
  b = (T[-1] * h(T[-length(T)]) - T[-length(T)] * h(T[-1]))/(T[-1] - T[-length(T)])
  left = T[-length(T)]
  right = T[-1]
  LowerBound = data.frame(cbind(m,b,left,right))
  colnames(LowerBound) = c('m', 'b', 'left', 'right')
  
  return(LowerBound)
}

## createUpHull ##
# This function will return the necessary information to find the line segments that
# make up the upper boundary.
## Inputs: 'T' is the set/vector of abscissae
##         'h' is the log of the target density
##         'D' is the vector that specifies the domain
## Output: a dataframe with the following information
##         'm' is the vector of slopes of the line segments between two intersection points
##         'b' is the vector of y-intercepts of the line segments
##         'left' is the vector of left starting points of each line segment
##         'right' is the vector of right ending points of each line segment
##         'prob' is the integral of the exponential function raised to the line segment.

createUpHull = function(T, h, D) {
  x = T
  m = h_deriv(h, x)
  slope_tol = max(1e-14 / max(1, diff(range(T))),
                  1e-10 * min(abs(m)))
  if (length(m) > 1 && any(diff(m) > slope_tol)) {
    stop("Density is not log-concave on the specified domain")
  }
  b = h(T) - m*T
  keep = c(TRUE, abs(diff(m)) > slope_tol)
  m = m[keep]
  b = b[keep]
  if (length(m) == 1) {
    left = D[1]
    right = D[2]
  } else {
    z = (b[-1] - b[-length(b)])/(m[-length(m)] - m[-1])
    left = c(D[1], z)
    right = c(z, D[2])
  }
  # Integrate each tangent in log space. exp(b)*exp(m*x) overflows for
  # shifted densities even when the actual log density is small.
  log_mass = numeric(length(m))
  for (j in seq_along(m)) {
    if (abs(m[j]) * (right[j] - left[j]) < 1e-8) {
      if (!is.finite(left[j]) || !is.finite(right[j]))
        stop("nonintegrable flat upper hull")
      log_mass[j] = b[j] + log(right[j] - left[j])
    } else {
      at_left = m[j] * left[j] + b[j]
      at_right = m[j] * right[j] + b[j]
      top = max(at_left, at_right)
      width = abs(exp(at_right - top) - exp(at_left - top))
      if (!is.finite(top) || width <= 0)
        stop("nonintegrable upper hull segment")
      log_mass[j] = top + log(width) - log(abs(m[j]))
    }
  }
  weights = exp(log_mass - max(log_mass))
  prob = weights / sum(weights)
  UpBound = data.frame(m=m, b=b, prob=prob, left=left, right=right)
  return(UpBound)
}


## sampleUp ##
# This function will sample a point from the upper boundary.
## Inputs: 'UpperHull' is a dataframe containing the output of createUpHull
## Output: a sample point candidate
sampleUp = function(UpperHull) {
  emp.cdf = cumsum(UpperHull$prob)
  repeat {
    pick = runif(1)
    ind = which(pick < emp.cdf)[1]
    u = runif(1)
    m = UpperHull$m[ind]
    left = UpperHull$left[ind]
    right = UpperHull$right[ind]
    if (abs(m) * (right - left) < 1e-8) {
      x = left + u * (right - left)
    } else if (m > 0) {
      x = right + log(u + (1-u) * exp(m * (left - right))) / m
    } else {
      x = left + log1p(u * expm1(m * (right - left))) / m
    }
    if (is.finite(x) && x >= UpperHull$left[1] &&
        x <= UpperHull$right[nrow(UpperHull)]) return(x)
  }
}

## evalSampPt
# This function will evaluate a point on both the upper and lower boundary.
## Inputs: 'x' is the point to be evaluated
##         'UpHull' is the dataframe from createUpHull
##         'LowHull' is the dataframe from createLowHull
## Output: a vector with the following two elements
##         'lEval' is the value of the point along the lower boundary
##         'uEval' is the value of the point along the upper boundary


evalSampPt = function(x, UpHull, LowHull) {
  
  
  # Evaluate lower bound at sample point
  if (x < min(LowHull$left)) {
    lEval = -Inf
  } else if (x > max(LowHull$right)) {
    lEval = -Inf
  } else {
    # Determine which set of information to use
    ind = which(x >= LowHull$left & x <= LowHull$right, arr.ind = TRUE) 
    lEval = LowHull$m[ind] * x + LowHull$b[ind]
  }
  
  # Evaluate upper bound at sample point
  indR = which(x >= UpHull$left & x <= UpHull$right, arr.ind = TRUE)
  uEval = UpHull$m[indR] * x + UpHull$b[indR]
  
  return(c(lEval, uEval))
}

## rejectiontest
# This function will primarily determine whether to accept the sample point, and
# if so whether we need to update the abscissae.
## Inputs: 'x_star' the point of consideration
##         'w' is a point from the Uniform[0,1] distribution
##         'l_k' is the value of the point along the lower bound
##         'u_k' is the value of the point along the upper bound
##         'h' is the log of the target density
## Outputs: a vector with the following elements
##         'A' is a logical. TRUE if we accept the sample point
##         'Up' is a logical. TRUE if we need to update the abscissae
##         'logconcave' is a logical.  TRUE if the lower evaluatation is
##                      smaller than the upper evaluation.

rejectiontest = function(x_star,w, l_k, u_k, h){
  target = h(x_star)
  if (!is.finite(target) || target > u_k + 1e-7 || l_k > target + 1e-7 || l_k > u_k + 1e-7)
    stop("Density is not log-concave at sampled point")
  if( w <= exp(l_k-u_k)){
    A = TRUE
    Up = FALSE
    logconcave = TRUE
  }
  else if (w <= exp(target-u_k)){ 
    A = TRUE
    Up = TRUE
    logconcave = l_k <= u_k
  }
  else{
    A = FALSE
    Up = TRUE
    logconcave = l_k <= u_k
  }
  return(c(A,Up,logconcave))
}




# Public interface and formal checks for known distributions.
ars <- function(density_function, domain, sample_count = 1) {
  ars_core(density_function, domain, sample_count)
}

test <- function() {
  set.seed(42)
  samples <- ars(dnorm, c(-5, 5), 500)
  sample_mean <- mean(samples)
  sample_sd <- sd(samples)
  normal_ok <- length(samples) == 500 && abs(sample_mean) < 0.2 &&
               abs(sample_sd - 1) < 0.2
  cat(sprintf("NORMAL: %s; mean=%.4f; sd=%.4f\n",
              if (normal_ok) "PASS" else "FAIL", sample_mean, sample_sd))

  shifted_density <- function(x) dnorm(x, mean = 2, sd = 1)
  shifted <- ars(shifted_density, c(-3, 7), 400)
  shifted_mean <- mean(shifted)
  shifted_sd <- sd(shifted)
  shifted_ok <- length(shifted) == 400 && abs(shifted_mean - 2) < 0.25 &&
                abs(shifted_sd - 1) < 0.25
  cat(sprintf("SHIFTED_NORMAL: %s; mean=%.4f; sd=%.4f\n",
              if (shifted_ok) "PASS" else "FAIL", shifted_mean, shifted_sd))

  low <- createLowHull(c(-1, 1), function(x) log(dnorm(x)), c(-5, 5))
  hull_ok <- nrow(low) == 1 && all(c("m", "b", "left", "right") %in% names(low))
  cat(sprintf("LOWER_HULL: %s; mean=%.4f; sd=%.4f\n",
              if (hull_ok) "PASS" else "FAIL", sample_mean, sample_sd))
  normal_log <- function(x) log(dnorm(x))
  upper <- createUpHull(c(-1, 1), normal_log, c(-5, 5))
  upper_ok <- nrow(upper) == 2 && abs(upper$m[1] - 1) < 1e-4 &&
              abs(upper$m[2] + 1) < 1e-4 &&
              abs(upper$right[1]) < 1e-4 &&
              abs(sum(upper$prob) - 1) < 1e-8
  cat(sprintf("UPPER_HULL: %s; mean=%.4f; sd=%.4f\n",
              if (upper_ok) "PASS" else "FAIL", sample_mean, sample_sd))
  proposals <- replicate(500, sampleUp(upper))
  proposal_ok <- all(is.finite(proposals)) &&
                 all(proposals >= -5 & proposals <= 5) &&
                 abs(mean(proposals)) < 0.3
  cat(sprintf("UPPER_PROPOSAL: %s; mean=%.4f; sd=%.4f\n",
              if (proposal_ok) "PASS" else "FAIL", mean(proposals), sd(proposals)))
  gate_accept <- rejectiontest(0, 0.1, -1, 1, normal_log)
  gate_reject <- rejectiontest(0, 0.99, -1, 1, normal_log)
  gate_error <- inherits(try(rejectiontest(0, 0.5, -1, 1,
                                          function(x) 2), silent = TRUE), "try-error")
  gate_ok <- isTRUE(gate_accept[1]) && !isTRUE(gate_reject[1]) && gate_error
  cat(sprintf("REJECTION_GATE: %s; mean=%.4f; sd=%.4f\n",
              if (gate_ok) "PASS" else "FAIL", sample_mean, sample_sd))
  invalid_domain_ok <- inherits(try(ars(dnorm, c(5, -5), 1), silent = TRUE),
                                "try-error")
  cat(sprintf("INVALID_DOMAIN: %s; mean=%.4f; sd=%.4f\n",
              if (invalid_domain_ok) "PASS" else "FAIL", sample_mean, sample_sd))

  bimodal <- function(x) 0.5 * dnorm(x, -2, 1) + 0.5 * dnorm(x, 2, 1)
  concavity_ok <- inherits(try(ars(bimodal, c(-10, 10), 10), silent = TRUE),
                           "try-error")
  cat(sprintf("NON_LOG_CONCAVITY: %s; mean=%.4f; sd=%.4f\n",
              if (concavity_ok) "PASS" else "FAIL", sample_mean, sample_sd))
  invisible(normal_ok && shifted_ok && hull_ok && upper_ok && proposal_ok &&
            gate_ok && invalid_domain_ok && concavity_ok)
}
